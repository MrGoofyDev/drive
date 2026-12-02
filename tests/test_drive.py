import io
import tempfile
import unittest
from pathlib import Path

from app import create_app


class GoofyDriveApiTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": str(root / "database" / "test.db"),
                "UPLOAD_DIR": str(root / "storage" / "uploads"),
                "TRASH_DIR": str(root / "storage" / "trash"),
                "MAX_CONTENT_LENGTH": 1024 * 1024,
                "MAX_FILE_SIZE": 1024 * 1024,
                "STORAGE_LIMIT": 0,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self):
        self.temporary.cleanup()

    def create_folder(self, name, parent_id=None):
        response = self.client.post("/api/folders", json={"name": name, "parent_id": parent_id})
        self.assertEqual(response.status_code, 201)
        return response.get_json()["item"]

    def upload(self, name, content, parent_id=None):
        data = {"files": (io.BytesIO(content), name)}
        if parent_id:
            data["parent_id"] = parent_id
        response = self.client.post("/api/upload", data=data, content_type="multipart/form-data")
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        return response.get_json()["items"][0]

    def test_upload_persists_on_disk_downloads_and_previews(self):
        item = self.upload("hello.txt", b"Hello GoofyDrive")
        upload_path = Path(self.app.config["UPLOAD_DIR"]) / self._stored_name(item["id"])
        self.assertTrue(upload_path.is_file())
        self.assertEqual(upload_path.read_bytes(), b"Hello GoofyDrive")
        download = self.client.get(f"/api/files/{item['id']}/download")
        self.assertEqual(download.data, b"Hello GoofyDrive")
        download.close()
        self.assertEqual(self.client.get(f"/api/files/{item['id']}/preview").get_json()["text"], "Hello GoofyDrive")
        self.assertEqual(self.client.get("/api/stats").get_json()["storage_used"], len(b"Hello GoofyDrive"))
        restarted = create_app(
            {
                "TESTING": True,
                "DATABASE": self.app.config["DATABASE"],
                "UPLOAD_DIR": self.app.config["UPLOAD_DIR"],
                "TRASH_DIR": self.app.config["TRASH_DIR"],
            }
        ).test_client()
        self.assertEqual(restarted.get(f"/api/items/{item['id']}").status_code, 200)

    def test_nested_folder_move_trash_and_restore(self):
        parent = self.create_folder("Projects")
        child = self.create_folder("Notes", parent["id"])
        item = self.upload("readme.txt", b"saved", child["id"])
        root_list = self.client.get("/api/items").get_json()["items"]
        self.assertEqual([entry["name"] for entry in root_list], ["Projects"])

        moved = self.client.patch(f"/api/items/{item['id']}", json={"parent_id": parent["id"]})
        self.assertEqual(moved.status_code, 200)
        self.assertEqual(moved.get_json()["item"]["parent_id"], parent["id"])
        self.assertEqual(self.client.patch(f"/api/items/{parent['id']}", json={"parent_id": child["id"]}).status_code, 400)

        self.assertEqual(self.client.delete(f"/api/items/{parent['id']}").status_code, 204)
        trash = self.client.get("/api/trash").get_json()["items"]
        self.assertEqual([entry["name"] for entry in trash], ["Projects"])
        trash_path = Path(self.app.config["TRASH_DIR"]) / self._stored_name(item["id"])
        self.assertTrue(trash_path.is_file())
        self.assertEqual(self.client.post(f"/api/trash/{parent['id']}/restore").status_code, 200)
        upload_path = Path(self.app.config["UPLOAD_DIR"]) / self._stored_name(item["id"])
        self.assertTrue(upload_path.is_file())
        download = self.client.get(f"/api/files/{item['id']}/download")
        self.assertEqual(download.data, b"saved")
        download.close()

    def test_duplicate_names_use_distinct_disk_files_and_extension_is_checked(self):
        first = self.upload("same.txt", b"first")
        second = self.upload("same.txt", b"second")
        self.assertNotEqual(self._stored_name(first["id"]), self._stored_name(second["id"]))
        self.assertEqual(self.client.post("/api/upload", data={"files": (io.BytesIO(b"x"), "../bad.exe")}, content_type="multipart/form-data").status_code, 400)
        self.assertEqual(self.client.get("/api/search?q=same").get_json()["items"].__len__(), 2)

    def test_restore_does_not_overwrite_a_file_at_its_original_disk_name(self):
        item = self.upload("restore.txt", b"original data")
        original_internal_name = self._stored_name(item["id"])
        self.assertEqual(self.client.delete(f"/api/items/{item['id']}").status_code, 204)
        occupied_path = Path(self.app.config["UPLOAD_DIR"]) / original_internal_name
        occupied_path.write_bytes(b"keep this existing file")

        self.assertEqual(self.client.post(f"/api/trash/{item['id']}/restore").status_code, 200)
        self.assertEqual(occupied_path.read_bytes(), b"keep this existing file")
        self.assertNotEqual(self._stored_name(item["id"]), original_internal_name)
        download = self.client.get(f"/api/files/{item['id']}/download")
        self.assertEqual(download.data, b"original data")
        download.close()

    def _stored_name(self, item_id):
        with self.app.app_context():
            import sqlite3

            db = sqlite3.connect(self.app.config["DATABASE"])
            try:
                return db.execute("SELECT stored_name FROM items WHERE id = ?", (item_id,)).fetchone()[0]
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
