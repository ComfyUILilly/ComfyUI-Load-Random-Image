"""Standalone implementation of the Load Random Image | sokes 🦬 node.

Originally extracted from ComfyUI-Sokes-Nodes by Mike Sokol.
See LICENSE and NOTICE.md for attribution and license information.
"""

from __future__ import annotations

import glob
import hashlib
import os
import random
import re
from typing import Iterable

import numpy as np
import torch
from PIL import Image, ImageOps

try:
    import folder_paths
except ImportError:  # Allows importing the module for static checks outside ComfyUI.
    folder_paths = None


class LoadRandomImageSokes:
    """Load one or more images from paths, folders, and glob patterns."""

    IMG_EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp", ".webp")
    CATEGORY = "Sokes 🦬/Loaders"
    RETURN_TYPES = ("IMAGE", "MASK", "LIST")
    RETURN_NAMES = ("image", "mask", "image_path")
    FUNCTION = "load_image_or_file"
    OUTPUT_NODE = True

    def __init__(self) -> None:
        if folder_paths is not None:
            self.output_dir = folder_paths.get_temp_directory()
        else:
            self.output_dir = os.path.join(os.path.dirname(__file__), "temp")
        self.type = "temp"
        os.makedirs(self.output_dir, exist_ok=True)

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "folder_path": ("STRING", {"default": "", "multiline": True}),
                "filename_optional": ("STRING", {"default": "", "multiline": False}),
                "search_subfolders": ("BOOLEAN", {"default": False}),
                "n_images": ("INT", {"default": 1, "min": -1, "max": 100}),
                "seed": ("INT", {"default": 0, "min": 0, "max": 0xFFFFFFFFFFFFFFFF}),
                "sort": ("BOOLEAN", {"default": False}),
                "export_with_alpha": ("BOOLEAN", {"default": False}),
            }
        }

    @classmethod
    def _is_image_file(cls, path: str) -> bool:
        return os.path.isfile(path) and path.lower().endswith(cls.IMG_EXTENSIONS)

    @classmethod
    def _find_images_in_directory(cls, directory: str, recursive: bool) -> list[str]:
        """Find supported images without depending on the source repository's helper."""
        if not os.path.isdir(directory):
            return []

        found: list[str] = []
        if recursive:
            for root, _, filenames in os.walk(directory):
                for filename in filenames:
                    candidate = os.path.join(root, filename)
                    if cls._is_image_file(candidate):
                        found.append(os.path.normpath(os.path.abspath(candidate)))
        else:
            try:
                names = os.listdir(directory)
            except OSError as exc:
                print(f"[Load Random Image] Could not list '{directory}': {exc}")
                return []
            for filename in names:
                candidate = os.path.join(directory, filename)
                if cls._is_image_file(candidate):
                    found.append(os.path.normpath(os.path.abspath(candidate)))
        return found

    def _get_all_matching_images(
        self, folder_path: str, filename_optional: str, search_subfolders: bool
    ) -> list[str]:
        """Resolve newline/pipe-separated roots, direct files, directories, and glob patterns."""
        image_paths: list[str] = []
        roots = [part.strip() for part in folder_path.replace("\n", "|").split("|") if part.strip()]

        for root in roots:
            if os.path.isfile(root):
                if self._is_image_file(root):
                    image_paths.append(os.path.normpath(os.path.abspath(root)))
                continue

            pattern = os.path.join(root, filename_optional)
            try:
                matches = glob.glob(pattern, recursive=True)
            except (OSError, ValueError) as exc:
                print(f"[Load Random Image] Invalid glob pattern '{pattern}': {exc}")
                continue

            for match in matches:
                absolute_match = os.path.abspath(match)
                if os.path.isfile(absolute_match):
                    if self._is_image_file(absolute_match):
                        image_paths.append(os.path.normpath(absolute_match))
                elif os.path.isdir(absolute_match):
                    image_paths.extend(
                        self._find_images_in_directory(absolute_match, search_subfolders)
                    )

        return image_paths

    @staticmethod
    def _validate_image(path: str) -> None:
        """Ask Pillow to verify the file without relying on the removed stdlib imghdr."""
        with Image.open(path) as image:
            image.verify()

    @staticmethod
    def _load_image(path: str, final_image_mode: str):
        try:
            with Image.open(path) as source:
                image = ImageOps.exif_transpose(source)
                original_has_alpha = (
                    image.mode in ("RGBA", "LA")
                    or (image.mode == "P" and "transparency" in image.info)
                )
                converted = image.convert(final_image_mode)

                image_array = np.asarray(converted, dtype=np.float32) / 255.0
                image_tensor = torch.from_numpy(image_array.copy())[None, ...]

                if original_has_alpha:
                    alpha_image = image.convert("RGBA") if final_image_mode == "RGB" else converted
                    mask_array = np.asarray(alpha_image.getchannel("A"), dtype=np.float32) / 255.0
                else:
                    mask_array = np.ones(image_tensor.shape[1:3], dtype=np.float32)

                mask_tensor = torch.from_numpy(mask_array.copy())[None, ...]
                return image_tensor, mask_tensor, converted.copy()
        except FileNotFoundError:
            raise FileNotFoundError(f"Image not found: {os.path.basename(path)}") from None
        except Exception as exc:
            raise RuntimeError(
                f"Error loading/processing image {os.path.basename(path)}: {exc}"
            ) from exc

    @staticmethod
    def _natural_sort_key(path: str):
        return [
            int(part) if part.isdigit() else part.lower()
            for part in re.split(r"([0-9]+)", os.path.basename(path))
        ]

    def _make_preview(self, images: Iterable[Image.Image], paths: list[str]) -> list[dict]:
        preview_items: list[dict] = []
        preview_subfolder = "load_random_image_previews"
        preview_directory = os.path.join(self.output_dir, preview_subfolder)
        try:
            os.makedirs(preview_directory, exist_ok=True)
        except OSError as exc:
            print(f"[Load Random Image] Could not create preview directory: {exc}")
            return preview_items

        for index, image in enumerate(images):
            try:
                identity = f"{paths[index]}_{index}".encode("utf-8", errors="replace")
                filename = f"preview_{hashlib.sha1(identity).hexdigest()[:12]}.png"
                image.save(os.path.join(preview_directory, filename), compress_level=4)
                preview_items.append(
                    {"filename": filename, "subfolder": preview_subfolder, "type": self.type}
                )
            except Exception as exc:
                print(f"[Load Random Image] Preview failed for '{os.path.basename(paths[index])}': {exc}")
        return preview_items

    def load_image_or_file(
        self,
        folder_path,
        filename_optional,
        search_subfolders,
        n_images,
        seed,
        sort,
        export_with_alpha,
    ):
        if not folder_path or not folder_path.strip():
            print("[Load Random Image] folder_path is empty; returning a black placeholder image.")
            black_image = torch.zeros((1, 64, 64, 3), dtype=torch.float32)
            white_mask = torch.ones((1, 64, 64), dtype=torch.float32)
            return (black_image, white_mask, [""])

        found_paths = self._get_all_matching_images(
            folder_path, filename_optional, search_subfolders
        )
        valid_paths: set[str] = set()
        for path in sorted(set(found_paths)):
            try:
                self._validate_image(path)
                valid_paths.add(path)
            except Exception as exc:
                if os.path.exists(path):
                    print(f"[Load Random Image] Skipping invalid image '{os.path.basename(path)}': {exc}")

        selection_pool = [path for path in found_paths if path in valid_paths]
        if not selection_pool:
            raise FileNotFoundError(
                "No valid images found for "
                f"folder='{folder_path}' and filename='{filename_optional}'. "
                "Check paths, wildcards, and permissions."
            )

        available_count = len(selection_pool)
        get_last = n_images == -1
        should_sort = bool(sort or get_last)
        if should_sort:
            selection_pool.sort(key=self._natural_sort_key)

        if get_last:
            selected_paths = [selection_pool[-1]]
        else:
            actual_count = min(n_images, available_count) if n_images > 0 else available_count
            if actual_count == 0:
                raise ValueError("Zero images to load after filtering valid images.")
            if n_images > 0 and actual_count < n_images:
                print(
                    f"[Load Random Image] Requested {n_images} images, "
                    f"but only {available_count} are available; loading {actual_count}."
                )

            if should_sort:
                start_index = (seed - 1) % available_count if seed > 0 else 0
                selected_paths = [
                    selection_pool[(start_index + offset) % available_count]
                    for offset in range(actual_count)
                ]
            else:
                shuffled = list(selection_pool)
                random.Random(seed).shuffle(shuffled)
                selected_paths = shuffled[:actual_count]

        if not selected_paths:
            raise ValueError("No images were selected to load.")

        final_image_mode = "RGB"
        if export_with_alpha:
            for path in set(selected_paths):
                try:
                    with Image.open(path) as image:
                        if (
                            image.mode in ("RGBA", "LA")
                            or (image.mode == "P" and "transparency" in image.info)
                        ):
                            final_image_mode = "RGBA"
                            break
                except Exception:
                    continue

        if export_with_alpha and final_image_mode == "RGB":
            print("[Load Random Image] No alpha channel found; output remains RGB.")

        image_tensors = []
        mask_tensors = []
        loaded_paths = []
        preview_images = []
        first_shape = None

        for path in selected_paths:
            try:
                image_tensor, mask_tensor, preview_image = self._load_image(path, final_image_mode)
                current_shape = tuple(image_tensor.shape[1:4])
                if first_shape is None:
                    first_shape = current_shape
                elif current_shape != first_shape:
                    print(
                        "[Load Random Image] Warning: image dimensions/channels differ. "
                        "ComfyUI batch tensors require matching dimensions."
                    )
                image_tensors.append(image_tensor)
                mask_tensors.append(mask_tensor)
                loaded_paths.append(path)
                preview_images.append(preview_image)
            except Exception as exc:
                print(f"[Load Random Image] Skipping '{os.path.basename(path)}': {exc}")

        if not image_tensors:
            raise ValueError("No images were successfully loaded into tensors.")

        try:
            image_batch = torch.cat(image_tensors, dim=0)
            mask_batch = torch.cat(mask_tensors, dim=0)
        except RuntimeError as exc:
            raise ValueError(
                "Selected images have different dimensions and cannot be combined into one batch. "
                "Use a folder containing images with matching dimensions."
            ) from exc

        ui_images = self._make_preview(preview_images, loaded_paths)
        return {"ui": {"images": ui_images}, "result": (image_batch, mask_batch, loaded_paths)}

    @classmethod
    def IS_CHANGED(
        cls,
        folder_path,
        filename_optional,
        search_subfolders,
        n_images,
        seed,
        sort,
        export_with_alpha,
    ):
        if not folder_path or not folder_path.strip():
            return f"empty_{seed}"

        instance = cls()
        paths = instance._get_all_matching_images(
            folder_path, filename_optional, search_subfolders
        )
        if not paths:
            return f"no_files_{folder_path}_{filename_optional}_{search_subfolders}"

        hasher = hashlib.sha256()
        for path in sorted(set(paths)):
            hasher.update(path.encode("utf-8", errors="replace"))
            try:
                hasher.update(str(os.path.getmtime(path)).encode("ascii"))
            except OSError:
                hasher.update(b"missing")

        parameters = (
            search_subfolders,
            n_images,
            seed,
            sort,
            export_with_alpha,
            filename_optional,
        )
        hasher.update(repr(parameters).encode("utf-8"))
        return hasher.hexdigest()


NODE_CLASS_MAPPINGS = {
    "Load Random Image | sokes 🦬": LoadRandomImageSokes,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "Load Random Image | sokes 🦬": "Load Random Image 🦬",
}
