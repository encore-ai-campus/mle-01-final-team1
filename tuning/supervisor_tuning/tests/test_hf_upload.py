from contextlib import nullcontext
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from engine.hf_upload import upload, FILES
from engine.primary_data import adapter_digest


class UploadTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.w = Mock(out=Path(tmp.name), cfg={'smoke': False})
        self.w.execution.return_value = nullcontext()
        self.w._final_ready.return_value = {'model_revision': 'rev'}
        self.folder = self.w.out / 'final/adapter'
        self.folder.mkdir(parents=True)
        (self.folder / FILES[0]).write_text('{"peft_type":"LORA","base_model_name_or_path":"org/base"}')
        (self.folder / FILES[1]).write_bytes(b'weights')
        (self.folder / '.env').write_text('excluded')
        self.w._verified_adapter_hash = adapter_digest(self.folder)
        client = patch('engine.hf_upload._client')
        self.api = client.start().return_value
        self.addCleanup(client.stop)
        self.api.whoami.return_value = {'name': 'owner'}
        self.api.model_info.return_value = Mock(private=True, id='owner/model')

    def test_private_files(self):
        def inspect(**kwargs):
            self.assertEqual({p.name for p in Path(kwargs['folder_path']).iterdir()}, set(FILES))
            return Mock(oid='123')
        self.api.upload_folder.side_effect = inspect
        self.assertEqual(upload(self.w, 'model'), 'https://huggingface.co/owner/model/commit/123')
        self.api.create_repo.assert_called_once_with(repo_id='owner/model', repo_type='model',
                                                     private=True, exist_ok=False)
        self.assertEqual(self.api.model_info.call_count, 2)

    def test_public_blocked(self):
        self.api.model_info.return_value.private = False
        with self.assertRaises(RuntimeError):
            upload(self.w, 'model')
        self.api.upload_folder.assert_not_called()

    def test_changed_weights_blocked(self):
        (self.folder / FILES[1]).write_bytes(b'changed')
        with self.assertRaises(ValueError):
            upload(self.w, 'model')
        self.api.create_repo.assert_not_called()
