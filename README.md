# ComfyUI Load Random Image 🦬

A standalone ComfyUI custom-node package containing only **Load Random Image | sokes 🦬**, separated from [ComfyUI-Sokes-Nodes](https://github.com/m-sokes/ComfyUI-Sokes-Nodes).

## Features

- Load one or more images from one or more folders.
- Accept multiple roots separated by a newline or `|`.
- Accept direct image paths and glob patterns in `filename_optional`.
- Optionally search inside subfolders.
- Select a deterministic random batch using `seed`.
- Sort naturally by filename; with sorting enabled, a positive seed selects the starting position.
- Set `n_images` to `-1` to load only the naturally last-sorted image, or `0` to load all matches.
- Optionally preserve alpha as RGBA output.
- Return the image batch, alpha mask batch, and absolute paths to successfully loaded files (destination paths when files were moved).
- Optionally prevent repeated random selections with a persistent shuffle bag.
- Optionally move successfully loaded source images into a configured destination folder.

## Installation

1. Place this folder in `ComfyUI/custom_nodes/`.
2. Restart ComfyUI.
3. Find **Load Random Image 🦬** under **Sokes 🦬/Loaders**.

No additional Python packages are listed because the node uses core packages already supplied by ComfyUI: PyTorch, NumPy, and Pillow.

## Inputs

| Input | Description |
| --- | --- |
| `folder_path` | One or more folder paths, separated by newlines or vertical bars. A direct image file path is also accepted. |
| `filename_optional` | Optional filename or glob pattern, such as `*.png` or `*reference*`. |
| `search_subfolders` | Search inside matched directories recursively. |
| `n_images` | Number of images. `-1` selects the last naturally sorted image; `0` loads all matches. |
| `seed` | Reproducible selection seed. |
| `sort` | Sort by natural filename order instead of random order. |
| `export_with_alpha` | Output RGBA when at least one selected image has alpha. |
| `avoid_duplicates` | When enabled, random mode does not reuse a path until the current shuffle bag is exhausted. Defaults to off. |
| `move_used_images` | Move successfully loaded source image files after the output batch has been created. Defaults to off. |
| `move_destination` | Destination folder for moved images. Required only when `move_used_images` is enabled. Relative paths are resolved from the ComfyUI working directory; an absolute path is recommended. |

### Duplicate prevention

Enable **avoid_duplicates** to use a persistent shuffle bag for random selection (`n_images > 0` and `sort = false`).

- A selected image is removed from that folder scope's remaining bag.
- The bag is saved persistently across ComfyUI restarts. Newer ComfyUI versions use the private `ComfyUI/user/__load_random_image/selection_history.json` system-user directory; older versions fall back to `ComfyUI/user/default/comfyui-load-random-image/selection_history.json`.
- Each configured folder/pattern search scope has its own history. Separate folder paths do not consume each other's selections.
- When the bag is exhausted, it is shuffled again for a new cycle. The node avoids repeating the last image immediately when there is more than one candidate.
- If one request reaches the end of a cycle, the node can continue into the next cycle to fill the requested batch, without returning the same path twice in that batch.
- If only one image matches, repeating it on later executions is unavoidable.
- ComfyUI caching is bypassed while this option is active in random mode, so an unchanged workflow still selects a new image on each queue execution.

The option intentionally does not change the existing behavior of `n_images = -1`, `n_images = 0`, or `sort = true`.

To reset the history manually, stop ComfyUI and delete `selection_history.json` (and the accompanying `selection_history.lock`) from the active history directory. The file will be recreated automatically.

### Move used images

Enable **move_used_images** and set **move_destination** to move files after they have been loaded successfully and the output batch has been assembled. The node does not move invalid images, images that failed to load, or files when batch assembly fails. The move happens after the image tensors are in memory, so the `image` and `mask` outputs remain valid. The `image_path` output contains the new destination paths for files that were moved.

- The destination folder is created automatically when needed.
- Existing files are never overwritten. If a filename already exists, the node adds a suffix such as `_001` before the extension.
- A move failure is logged and the image remains usable; its original path is returned for that item.
- If the destination is inside a scanned source folder, it is excluded from recursive discovery so moved images are not selected again.
- Leave **move_used_images** disabled to preserve the original files and behavior.

## Outputs

- `image`: ComfyUI `IMAGE` batch.
- `mask`: Alpha mask batch; opaque images receive a fully white mask.
- `image_path`: List of absolute paths for the images that were loaded successfully; moved files use their destination paths.

All selected images in one batch must have matching dimensions. The node reports a clear error if PyTorch cannot concatenate different image sizes.

## Source and license

This project isolates and adapts the `Load Random Image | sokes 🦬` implementation from Mike Sokol's [ComfyUI-Sokes-Nodes](https://github.com/m-sokes/ComfyUI-Sokes-Nodes). The original MIT license and copyright notice are retained in [LICENSE](LICENSE); see [NOTICE.md](NOTICE.md) for details.
