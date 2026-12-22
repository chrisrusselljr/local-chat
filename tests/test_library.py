from localchat import config, library

from .support import TestCase


class LibraryTest(TestCase):
    def add(self, name: str, size: int = 10) -> None:
        path = config.MODELS / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"x" * size)

    def test_names_are_readable(self):
        names = {
            "Qwen4-35B-A3B-Uncensored-Q4_K_M.gguf": "Qwen4 35B Uncensored",
            "gemma-4-26B-A4B-it-UD-Q4_K_XL.gguf": "Gemma 4 26B",
            "gpt-oss-20b-MXFP4.gguf": "Gpt oss 20b",
            "Qwen4-35B-A3B-UD-Q4_K_M-00001-of-00002.gguf": "Qwen4 35B",
        }
        for file, name in names.items():
            self.assertEqual(library.display_name(config.MODELS / file), name)

    def test_vision_files_find_their_model(self):
        self.add("A-1B-Q4_K_M.gguf")
        self.add("mmproj-A-1B-BF16.gguf")
        self.add("B-1B-Q4_K_M.gguf")
        self.add("Gemma/C-1B-Q4_K_M.gguf")
        self.add("Gemma/mmproj-BF16.gguf")
        found = {m.name: m.projector and m.projector.name for m in library.installed()}
        expected = {"A 1B": "mmproj-A-1B-BF16.gguf", "B 1B": None}
        self.assertEqual(found, expected | {"C 1B": "mmproj-BF16.gguf"})

    def test_a_model_in_pieces_is_one_model(self):
        self.add("Big-9B-Q4_K_M-00001-of-00002.gguf", 10)
        self.add("Big-9B-Q4_K_M-00002-of-00002.gguf", 5)
        (model,) = library.installed()
        self.assertEqual(model.size, 15)

    def test_the_choice_is_kept_and_falls_back_to_the_largest(self):
        self.assertIsNone(library.chosen())
        self.add("Small-1B.gguf", 1)
        self.add("Large-9B.gguf", 9)
        self.assertEqual(library.chosen().name, "Large 9B")
        library.choose("Small-1B.gguf")
        self.assertEqual(library.chosen().name, "Small 1B")
        (config.MODELS / "Small-1B.gguf").unlink()
        self.assertEqual(library.chosen().name, "Large 9B")
        self.assertRaises(KeyError, library.choose, "gone.gguf")
