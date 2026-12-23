# Art on your wall

Add photos and a short info file, and the engine makes the 3D painting, the Android and iPhone AR files, the web page and the QR code.

## Add an artwork
1. On GitHub, open `artworks/_TEMPLATE/info.txt` and copy its text.
2. In `artworks`, choose **Add file > Create new file**. Type `big-bang-rosso/info.txt` as the name (small letters, numbers and `-`). Paste the text, fill it in and commit.
3. Open the new folder, choose **Add file > Upload files** and add the photos. Commit.
4. Wait a few minutes. The page is at `works/big-bang-rosso/`.

Step 2 shows a red cross in **Actions** until the photo from step 3 is there. That is normal. Any other problem is explained there in plain words.

## Photos
| File | Needed? | How |
|---|---|---|
| `front.jpg` | Yes | Straight, sharp, 2000 px or more, cropped to the edges of the painting |
| `light-left.jpg`, `light-right.jpg`, `light-top.jpg`, `light-bottom.jpg` | For real relief | Keep the phone still and move one lamp to each side |
| `video.mp4` | No | The video of the shot, up to 60 MB, or a YouTube link in `info.txt` |

If the painting has its own special frame, photograph it with the frame and use `frame: own` in `info.txt`.

iPhone `.heic` photos work too. Everything in this repository is public, including the original photos.

## Before going live
- Set `site` in `engine/settings.txt` to the final address. QR codes are made from it, so print them only after that.
- Set `demo: no` in the artwork's `info.txt`. This removes the demo note and lets search engines list the page.

## Run it on a computer
`pip install -r engine/requirements.txt`, then `python engine/build.py`
