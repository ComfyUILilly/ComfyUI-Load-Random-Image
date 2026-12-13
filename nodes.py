"""Standalone implementation of the Load Random Image | sokes node.

Originally extracted from ComfyUI-Sokes-Nodes by Mike Sokol.
See LICENSE and NOTICE.md for attribution and license information.
"""

from __future__ import annotations

import glob
import hashlib
import os
import random
import re
import shutil
import json
import tempfile
import threading
from contextlib import contextmanager
from typing import Iterable

import numpy as np
import torch
from PIL import Image, ImageOps

try:
    import folder_paths
except ImportError:  # Allows importing the module for static checks outside ComfyUI.
    folder_paths = None



_HISTORY_PROCESS_LOCK = threading.RLock()


def _history_storage_paths():
    """Return persistent history and lock paths inside ComfyUI's user directory."""
    storage_root = None
    if folder_paths is not None:
        try:
            get_system_user_directory = getattr(
                folder_paths, "get_system_user_directory", None
            )
            if callable(get_system_user_directory):
                storage_root = get_system_user_directory("load_random_image")
        except Exception as exc:
            print(f"[Load Random Image] Could not resolve ComfyUI system user directory: {exc}")

        if storage_root is None:
            try:
                get_user_directory = getattr(folder_paths, "get_user_directory", None)
                if callable(get_user_directory):
                    user_root = get_user_directory()
                    if user_root:
                        storage_root = os.path.join(
                            user_root, "default", "comfyui-load-random-image"
                        )
            except Exception as exc:
                print(f"[Load Random Image] Could not resolve ComfyUI user directory: {exc}")

        if storage_root is None:
            base_path = getattr(folder_paths, "base_path", None)
            if base_path:
                storage_root = os.path.join(
                    base_path, "user", "default", "comfyui-load-random-image"
                )

    if storage_root is None:
        storage_root = os.path.join(os.path.dirname(__file__), "data")

    return (
        os.path.join(storage_root, "selection_history.json"),
        os.path.join(storage_root, "selection_history.lock"),
    )


@contextmanager
def _history_file_lock(lock_path):
    """Serialize history updates between threads and separate ComfyUI processes."""
    os.makedirs(os.path.dirname(lock_path), exist_ok=True)
    with _HISTORY_PROCESS_LOCK:
        with open(lock_path, "a+b") as lock_file:
            if os.name == "nt":
                import msvcrt

                lock_file.seek(0, os.SEEK_END)
                if lock_file.tell() == 0:
                    lock_file.write(bytes([0]))
                    lock_file.flush()
                lock_file.seek(0)
                msvcrt.locking(lock_file.fileno(), msvcrt.LK_LOCK, 1)
            else:
                import fcntl

                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)

            try:
                yield
            finally:
                if os.name == "nt":
                    lock_file.seek(0)
                    msvcrt.locking(lock_file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def _selection_scope_key(folder_path, filename_optional, search_subfolders):
    """Give each configured folder/pattern search scope its own shuffle bag."""
    roots = []
    for line in folder_path.splitlines():
        roots.extend(part.strip() for part in line.split("|") if part.strip())
    normalized_roots = [
        os.path.normcase(os.path.realpath(os.path.expanduser(part)))
        for part in roots
    ]
    payload = {
        "roots": sorted(set(normalized_roots)),
        "filename_optional": filename_optional or "",
        "search_subfolders": bool(search_subfolders),
    }
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _write_history_atomically(history_path, history):
    """Write JSON safely so an interrupted shutdown cannot leave a partial file."""
    directory = os.path.dirname(history_path)
    os.makedirs(directory, exist_ok=True)
    file_descriptor, temporary_path = tempfile.mkstemp(
        prefix="selection_history_", suffix=".tmp", dir=directory
    )
    try:
        with os.fdopen(file_descriptor, "w", encoding="utf-8") as history_file:
            json.dump(history, history_file, ensure_ascii=False, indent=2)
            history_file.flush()
            os.fsync(history_file.fileno())
        os.replace(temporary_path, history_path)
    finally:
        if os.path.exists(temporary_path):
            try:
                os.remove(temporary_path)
            except OSError:
                pass


class LoadRandomImageSokes:
    """Load one or more images from paths, folders, and glob patterns."""

    IMG_EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp", ".webp")
    CATEGORY = "lilly"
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
                "avoid_duplicates": ("BOOLEAN", {"default": False, "tooltip": "Do not reuse images until the folder shuffle bag is exhausted. History is saved between restarts."}),
                "move_used_images": ("BOOLEAN", {"default": False, "tooltip": "Move successfully loaded source images to the destination folder after the batch is assembled."}),
                "move_destination": ("STRING", {"default": "", "multiline": False, "tooltip": "Destination folder for successfully loaded images. Used only when move_used_images is enabled."}),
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

    @staticmethod
    def _get_move_excluded_directory(
        folder_path: str, move_used_images: bool, move_destination: str
    ) -> str | None:
        """Exclude a nested move destination from its own recursive source scan."""
        if not move_used_images or not move_destination or not move_destination.strip():
            return None

        destination = os.path.normcase(
            os.path.realpath(
                os.path.abspath(
                    os.path.expandvars(os.path.expanduser(move_destination.strip()))
                )
            )
        )
        roots = [
            part.strip()
            for line in folder_path.splitlines()
            for part in line.split("|")
            if part.strip()
        ]

        for root in roots:
            root = os.path.abspath(os.path.expanduser(root))
            if os.path.isfile(root):
                root = os.path.dirname(root)
            elif not os.path.isdir(root):
                continue

            root_real = os.path.normcase(os.path.realpath(root))
            try:
                is_nested_destination = (
                    destination != root_real
                    and os.path.commonpath([destination, root_real]) == root_real
                )
            except ValueError:
                is_nested_destination = False

            if is_nested_destination:
                return destination

        return None

    def _get_all_matching_images(
        self,
        folder_path: str,
        filename_optional: str,
        search_subfolders: bool,
        exclude_directory: str | None = None,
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

        if exclude_directory:
            excluded_real = os.path.normcase(os.path.realpath(exclude_directory))
            filtered_paths = []
            for path in image_paths:
                try:
                    is_excluded = (
                        os.path.commonpath(
                            [os.path.normcase(os.path.realpath(path)), excluded_real]
                        )
                        == excluded_real
                    )
                except ValueError:
                    is_excluded = False
                if not is_excluded:
                    filtered_paths.append(path)
            image_paths = filtered_paths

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

    @staticmethod
    def _move_loaded_images(paths: list[str], destination: str) -> list[str]:
        """Move successfully loaded source files into a destination folder.

        Existing destination files are never overwritten. Name collisions receive
        an incrementing suffix, and files already inside the destination tree
        are left in place.
        """
        destination = os.path.abspath(
            os.path.expandvars(os.path.expanduser(destination.strip()))
        )
        try:
            os.makedirs(destination, exist_ok=True)
        except OSError as exc:
            raise RuntimeError(
                f"Could not create image move destination '{destination}': {exc}"
            ) from exc

        destination_real = os.path.normcase(os.path.realpath(destination))
        moved_paths: list[str] = []

        for source_path in paths:
            source_path = os.path.normpath(os.path.abspath(source_path))
            source_parent_real = os.path.normcase(
                os.path.realpath(os.path.dirname(source_path))
            )

            try:
                already_in_destination = (
                    os.path.commonpath([source_parent_real, destination_real])
                    == destination_real
                )
            except ValueError:
                # Different drives on Windows are not in the same directory tree.
                already_in_destination = False

            if already_in_destination:
                moved_paths.append(source_path)
                continue

            filename = os.path.basename(source_path)
            stem, extension = os.path.splitext(filename)
            target_path = os.path.join(destination, filename)
            suffix = 1
            while os.path.exists(target_path):
                target_path = os.path.join(
                    destination, f"{stem}_{suffix:03d}{extension}"
                )
                suffix += 1

            try:
                shutil.move(source_path, target_path)
                target_path = os.path.normpath(os.path.abspath(target_path))
                moved_paths.append(target_path)
                print(
                    "[Load Random Image] Moved used image: "
                    f"'{source_path}' -> '{target_path}'"
                )
            except OSError as exc:
                # Keep the loaded image usable even if the optional file move fails.
                print(
                    "[Load Random Image] Could not move used image "
                    f"'{source_path}' to '{target_path}': {exc}"
                )
                moved_paths.append(source_path)

        return moved_paths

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


    def _select_without_replacement(
        self,
        selection_pool,
        folder_path,
        filename_optional,
        search_subfolders,
        n_images,
        seed,
    ):
        """Select from a persistent per-folder shuffle bag without repeating paths."""
        path_by_id = {}
        for path in selection_pool:
            path_id = os.path.normcase(os.path.realpath(path))
            path_by_id.setdefault(path_id, path)

        all_ids = sorted(path_by_id)
        target_count = min(int(n_images), len(all_ids))
        if target_count <= 0:
            return []

        all_id_set = set(all_ids)
        scope_key = _selection_scope_key(
            folder_path, filename_optional, search_subfolders
        )
        history_path, lock_path = _history_storage_paths()

        with _history_file_lock(lock_path):
            try:
                with open(history_path, "r", encoding="utf-8") as history_file:
                    history = json.load(history_file)
            except FileNotFoundError:
                history = {"version": 1, "pools": {}}
            except json.JSONDecodeError as exc:
                print(
                    "[Load Random Image] Selection history JSON is invalid; "
                    f"starting with an empty history: {exc}"
                )
                history = {"version": 1, "pools": {}}

            if not isinstance(history, dict) or not isinstance(history.get("pools"), dict):
                history = {"version": 1, "pools": {}}

            pool_state = history["pools"].get(scope_key, {})
            if not isinstance(pool_state, dict):
                pool_state = {}

            previous_images = set(pool_state.get("images", []))
            cycle = max(0, int(pool_state.get("cycle", 0) or 0))
            last_selected = pool_state.get("last_selected")
            if last_selected not in all_id_set:
                last_selected = None

            # Keep the remaining order from the current cycle, remove deleted files,
            # and append newly discovered files as fresh entries in this cycle.
            remaining = []
            seen_remaining = set()
            for path_id in pool_state.get("remaining", []):
                if path_id in all_id_set and path_id not in seen_remaining:
                    remaining.append(path_id)
                    seen_remaining.add(path_id)

            new_ids = all_id_set - previous_images
            if new_ids:
                new_entries = sorted(new_ids)
                random.Random(f"{seed}:{scope_key}:{cycle}:new").shuffle(new_entries)
                remaining.extend(new_entries)

            def make_new_cycle(excluded_ids=()):
                candidates = [path_id for path_id in all_ids if path_id not in excluded_ids]
                random.Random(f"{seed}:{scope_key}:{cycle}").shuffle(candidates)
                # Avoid an immediate repeat when a new cycle starts on a later queue run.
                if (
                    not excluded_ids
                    and last_selected in candidates
                    and len(candidates) > 1
                    and candidates[0] == last_selected
                ):
                    candidates[0], candidates[1] = candidates[1], candidates[0]
                return candidates

            if not pool_state and not remaining:
                remaining = make_new_cycle()

            selected_ids = []
            while len(selected_ids) < target_count:
                if not remaining:
                    cycle += 1
                    # If this request crosses a cycle boundary, don't return the same
                    # image twice in this one output batch.
                    remaining = make_new_cycle(set(selected_ids))

                if not remaining:
                    break

                selected_id = remaining.pop(0)
                selected_ids.append(selected_id)
                last_selected = selected_id

            if not selected_ids:
                raise ValueError("No unused images could be selected.")

            history["version"] = 1
            history["pools"][scope_key] = {
                "images": all_ids,
                "remaining": remaining,
                "cycle": cycle,
                "last_selected": last_selected,
            }

            try:
                _write_history_atomically(history_path, history)
            except OSError as exc:
                raise RuntimeError(
                    "Could not save duplicate-prevention history to "
                    f"'{history_path}': {exc}"
                ) from exc

        return [path_by_id[path_id] for path_id in selected_ids]

    def load_image_or_file(
        self,
        folder_path,
        filename_optional,
        search_subfolders,
        n_images,
        seed,
        sort,
        export_with_alpha,
        avoid_duplicates=False,
        move_used_images=False,
        move_destination="",
    ):
        if not folder_path or not folder_path.strip():
            print("[Load Random Image] folder_path is empty; returning a black placeholder image.")
            black_image = torch.zeros((1, 64, 64, 3), dtype=torch.float32)
            white_mask = torch.ones((1, 64, 64), dtype=torch.float32)
            return (black_image, white_mask, [""])

        if move_used_images and not move_destination.strip():
            raise ValueError(
                "move_used_images is enabled, but move_destination is empty. "
                "Set a destination folder or disable move_used_images."
            )

        excluded_directory = self._get_move_excluded_directory(
            folder_path, move_used_images, move_destination
        )
        found_paths = self._get_all_matching_images(
            folder_path,
            filename_optional,
            search_subfolders,
            excluded_directory,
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
        elif avoid_duplicates and n_images > 0 and not sort:
            selected_paths = self._select_without_replacement(
                selection_pool,
                folder_path,
                filename_optional,
                search_subfolders,
                n_images,
                seed,
            )
        else:
            actual_count = min(n_images, available_count) if n_images > 0 else available_count
            if actual_count == 0:
                raise ValueError("Zero images to load after filtering valid images.")
            if actual_count < n_images and n_images > 0:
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

        if move_used_images:
            loaded_paths = self._move_loaded_images(loaded_paths, move_destination)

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
        avoid_duplicates=False,
        move_used_images=False,
        move_destination="",
    ):
        if avoid_duplicates and n_images > 0 and not sort:
            # NaN is intentionally never equal to itself, forcing ComfyUI to
            # execute this node again even when its widgets have not changed.
            return float("NaN")

        if not folder_path or not folder_path.strip():
            return f"empty_{seed}"

        instance = cls()
        excluded_directory = cls._get_move_excluded_directory(
            folder_path, move_used_images, move_destination
        )
        paths = instance._get_all_matching_images(
            folder_path,
            filename_optional,
            search_subfolders,
            excluded_directory,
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
            avoid_duplicates,
            move_used_images,
            move_destination,
        )
        hasher.update(repr(parameters).encode("utf-8"))
        return hasher.hexdigest()


NODE_CLASS_MAPPINGS = {
    "Load Random Image | lilly": LoadRandomImageSokes,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "Load Random Image | lilly": "Load Random Image lilly",
}
