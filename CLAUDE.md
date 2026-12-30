# Art on your wall: AR for paintings

Collectors scan a QR code, see a painting in 3D, and hang it on their own wall at its real size. No app to install. The first artist is Gabriele Maquignaz, shown by the Boutique Art Gallery in Breuil-Cervinia, Italy.

**Status on 28 December 2026:** working demo with two paintings and one sculpture (the sculpture is not published yet). Details are not confirmed yet. All work is on the branch `demo-relief-bang`. `main` is old and does not have the engine.

Live demo: https://mohamedaminemorchid.github.io/big-bang-ar/

This repository is public. Never commit private notes, prices, client names or passwords.

## How it works

```
artworks/<name>/  photos + info.txt        <- the only thing a person edits
      |  engine/build.py  (runs on GitHub after each push)
      v
works/<name>/     index.html, model.glb, model.usdz, poster.jpg, photo.jpg, QR code
      |  GitHub Pages
      v
phone             iPhone: Quick Look | Android: WebXR or Scene Viewer | no AR: camera view
```

| File | What it does |
|---|---|
| `engine/build.py` | Reads and checks `info.txt` and photos, writes pages, QR codes and the home page |
| `engine/model.py` | Photo to relief map to real-size 3D, then GLB (web, Android) and USDZ (iPhone) |
| `engine/sculpture.py` | For a sculpture: reads the 3D scan (`model.glb`), gives it its real height, writes GLB, USDZ and the poster |
| `engine/scan.py`, `engine/capture.swift` | Mac only. Photos of any object to a 3D model: checks the photos, then runs Apple Object Capture. Steps 1 to 5 of 6 are built |
| `engine/match.py` | Step 3: finds exactly how each photo looks at the model, and the lens. Used by `scan.py` |
| `engine/score.py`, `engine/outline.swift` | Steps 4 and 5: macOS finds the outline of the object in each photo, the model gets a score, and wrong parts are cut away if the score goes up |
| `engine/sculpture.html`, `engine/turn.js` | Sculpture page, with the same sections as the painting page. `turn.js` draws the sculpture and its real shadow; `light.js` moves the lamp on both pages |
| `engine/parts/yours.html` | "Make it yours": WhatsApp questions and contacts, the same on every artwork page |
| `engine/light.js` | Painting page: the lamp lights the real paint relief, and the shadow on the wall moves |
| `engine/parts/` | Pieces that the two pages share. `{{>file}}` puts one in |
| `engine/page.html` | Artwork page. `{{field}}` inserts text, `{{#field}}...{{/field}}` shows a part only if the field has a value |
| `engine/home.html`, `engine/wall.js` | Home page. One artwork: goes straight to it. Two or more: a first screen with the shot, then `#gallery` (all works), then the artist. `wall.js` is optional: the page is complete without it |
| `engine/paint-burst-new.js`, `engine/parts/shot.html` | The shot on the Big Bang page and the home page. `paint-burst-new.js` draws it (`paint-burst.js` is the older effect, kept as a backup, no page uses it), `shot.html` decides when it plays and brings the photo back |
| `engine/artist.txt` | Facts, quote and exhibitions on the home page. Change them here, and only with facts the artist agrees to |
| `engine/camera.js` | Camera view for phones without AR. Size comes from the distance to the wall |
| `engine/settings.txt` | Site address and gallery contacts used on every page |
| `.github/workflows/build.yml` | Runs the engine, commits the result, publishes the site |

There is no backend and no database. That is a decision, not something missing. See "Decisions".

## Commands

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r engine/requirements.txt
python engine/build.py          # only artworks that changed
python engine/build.py --all    # everything
python engine/scan.py scans/<name>           # check the photos of an object, then make the 3D model (Mac, 5 to 15 minutes)
python engine/scan.py scans/<name> --check   # only check the photos
python tools/test_scan.py                    # quick checks for scan.py
python tools/test_score.py                   # quick checks for score.py
python -m http.server 8000      # then open http://localhost:8000
```

AR needs HTTPS, so test AR on the live site. The local page is enough for 3D, text and layout.

## Rules

- `works/` and the root `index.html` are generated. Change `engine/` or `artworks/`, never the output.
- Run `git pull` before you start. GitHub commits the generated pages after each push.
- QR images can differ between computers even when the address is the same. Do not commit a QR change if the address did not change.
- A folder name in `artworks/` becomes the web address. Never rename it after its QR code is printed.
- The size in `info.txt` sets the size on the wall. Never guess it. If it is estimated, say so in a `#` comment.
- Never invent a title, year or technique. Leave the field empty.
- `demo: yes` shows the demo note and asks search engines not to list the page. Set `demo: no` only when the artist has confirmed the details.

## Things that break easily

**iPhone file (USDZ)**
- The painting must be turned so that +Y points out of the wall and -Z points up.
- It needs `preliminary:planeAnchoring:alignment = "vertical"`. Without it, the painting goes on the floor.
- Each mesh needs `subdivisionScheme = "none"`. Without it, newer iPhones can show a flat painting as an oval.
- Do not replace it with the viewer's automatic file or with Reality Converter. The automatic file is made for a floor, and Reality Converter needs the wall setting added by hand.

**Sculptures**
- `type: sculpture` in `info.txt`. They stand on a table or the floor: `horizontal` in the USDZ, `ar-placement="floor"` on the page. Paintings stay `vertical`.
- The scan needs a colour picture inside. Colours saved only on the points can look grey on an iPhone.
- What worked for the 3D shape: photos from all sides with the sculpture standing still on a table with a colourful pattern, then Apple's free Object Capture on a Mac. The same tool failed when the photos had few details around the sculpture. The table was then cut away and the horns were corrected to match the photos. That was done by hand, not by the engine.

**3D models from photos (`engine/scan.py`)**
- It must work for any object. Never put anything in it that fits one shape, and never invent shape: only cut what the photos prove wrong.
- The photos stay in `scans/`, which Git ignores, because they can show people and private rooms. The command refuses a folder that would be published.
- `3d/original.usdz` is locked and never changed. New photos make a new original, and the old one gets a date in its name.
- iPhone photos hold the tilt of the phone (Apple note, tag 8). It agreed with Object Capture within 2 degrees.
- Object Capture only keeps the model in its real place if it gets a box. Without one it moves the model to the middle, and a horn was cut off because of that. So `scan.py` always gives a box, and makes it bigger if the object touches its side.
- The finished model still sits a few millimetres away from its own cameras. `3d/match.json` holds the correction. Use it for every comparison with the photos.
- The score compares outlines: 100 means the same. "Too much" is model where the photo shows background, "missing" is the other way round. The ground is not counted.
- The cut is kept only if it wins in a fair test: the photos are in 4 groups, and each group judges a cut that was made without it. If it loses, there is no `3d/cut.glb` and the original stays the best model.
- At least 2 photos, and 1 in 10, must agree before anything is cut. Wrong surface is pressed back to the outline, because deleting it tore holes. Changed parts get their colour from the photos.
- Cutting cannot bring back missing shape. Only more photos can.
- `3d/compare.jpg` shows photo and model side by side. It contains the photos, so never publish it.
- Still to build: 6 real size, GLB and USDZ. When the cut was thrown away, step 6 must still take the ground away from the original.

**All pages: one look (`engine/parts/look.html`)**
- It follows "Painting page, his website style" in the design file from 28 December: dark warm wall `#1b1b1b`, copper `#86654a`, lamp `#ffe9c9`, titles in Playfair Display with a thin cross line, text in Poppins (both in `engine/font/`, with their licences). Every page uses it. Change colours, fonts and buttons only there, so the pages stay the same.
- `engine/light.js` moves the lamp. It writes `--u` and `--v`, and the CSS makes the shadow and the light on the wall from them.
- On a painting page people see the photo, not the 3D: the 3D is about 20 of 255 paler and its black frame looks grey. The 3D is there but see-through (`opacity: 0`), so it feels the finger. It shows only while someone turns it (`turned`) and in AR. The frame around the photo is CSS, in the colours of the last picture of the shot. The lamp picture shows only after "Touch the light" (`touched`).
- `photo.jpg` (2048 px or less, never enlarged) is for sharp screens and "Come closer". `poster.jpg` (900 px) is for everything else.
- The painting must be exactly as big as its measurement lines. `cameras()` in `build.py` works out where the 3D view stands. Keep the `99m` limit in `max-camera-orbit`: with `auto` the painting was 6% too big.
- The sofa is drawn at scale: 1 cm is .46% of the width.
- `look_1`, `look_2`... in `info.txt` make the "Come closer" part. Write only what everyone can see.
- The WhatsApp messages are in `asks()` in `build.py`.
- Older looks are kept in `scans/old-look-28-dec/` (night scene) and `scans/pale-look-28-dec/` (pale room, yellow lamp).

**Sculpture page**
- While scrolling, an artwork never gets bigger than on the first screen. A zoom was tried twice and rejected.
- Same order as a painting: first screen with a height line, a drawing to scale, "Walk around it", "Make it yours". The drawing is a wine bottle (30 cm) up to 60 cm high, a chair (85 cm) above that. It depends on a correct `height_cm`.
- Only the height is written beside it. The width changes when it turns.
- The picture before the 3D is ready comes from `walk.webp`. `seen()` in `build.py` measures it in cm.
- `look.html` has size rules for `#mv` on the painting page. The sculpture page must set its own, or the 3D view is cut off.
- The older dark page with the long scroll is kept in `scans/dark-sculpture-28-dec/`.

**Home page**
- Paintings hang on the wall, sculptures stand on a plinth. The order is: a painting with `paint_burst`, other paintings, sculptures.
- `works/<name>/walk.webp` holds 24 pictures of a sculpture from the side to the other side, so it turns as the visitor walks past. The engine makes it.
- Never hide a picture without a way back. The page was black once because of that. The shot hides the photo, so `shot.html` brings it back when: the phone has no WebGL2 or uses "less motion", the file is missing, nothing is ready after 3 seconds, or the animation stops moving.
- The shot plays by itself once per visit (one browser tab, `sessionStorage`), counted for each page. After that only "Replay the shot" (both pages) and "Slow motion" (painting page) play it, and the effect file is not even downloaded before a tap.
- The effect draws fewer points while it moves and full quality at the end. Measured on 30 December, M1 Mac, 1440 x 900 at x2, Safari's engine: about 60 frames per second, 33 before.
- The home page plays the same full shot as the painting page, with bags, bullet and frame, and has its own "Replay the shot".
- In a background tab, or when Safari opens a page early, the animation stands still. So the shot waits until the page is really seen, and counts as played only when it has landed.
- Slow connection: after 3 seconds the photo shows. The shot still plays when it is ready, up to 9 seconds later, if the visitor has not touched the page. `photo.jpg` loads only after the shot (`data-srcset`).
- A painting with a shot has the class `born`: on a computer it is 60% of the screen height, with the light behind it and the buttons beside the title. The other paintings keep the normal size.
- The shot needs `burst_center` in `info.txt` and a square painting. The end picture and the real one must be at the same place: `data-frame` is the frame edge divided by the width. The closed cut in `paint-burst-new.js` is drawn for the Big Bang of 2023; for another painting use `slit: false`.
- The quote has its source in `artist.txt` (`quote_link`) and on the page. No source, no quote.
- "All works" on every page goes to `#gallery`. Do not link it to the top of the home page.
- Every work in the gallery uses one scale, `--cm`, from the real sizes in `info.txt`. The "50 cm" line uses it too.
- The signature is inside the page itself, so a slow connection still shows it at once.

**Look of the paint**
- Relief strength is `1.25` in `relief_from_photo`. At `2.3` it looked like rough plastic beside the real painting.
- Photos are never enlarged. More sharpness has to come from a better photo.

**Page**
- `canActivateAR` is not ready the moment the model loads. The page checks it for a few seconds. Keep that.
- Some browsers have no 3D. The page then shows the photo instead of loading forever.

## Tested, and not tested

| | Result |
|---|---|
| iPhone, full AR, 23 December | Works. Upright on the wall, about 41 x 51 cm against a real 42 x 52 cm |
| iPhone after the later colour and texture fix | Not confirmed yet |
| Newer Android with full AR | Never tested on a real phone |
| Phone without AR, camera view | Works in a simulation. It did not work on the one cheap Android tried, cause unknown. Low priority |
| Real relief from 4 side-light photos | Works with made-up test photos only |
| Round paintings, white and wood frames, video button | Checked in a desktop browser only |

## Artworks now

- `untitled-2017`: the mask, 42 x 52 cm, with its own painted frame. The best one to show. Real title, technique and depth are unknown. 4 cm depth is a guess.
- `untitled-sculpture`: a leaping animal with long horns, made from 12 normal iPhone photos. Real title, size and material are unknown. 20 cm high is an estimate from an earlier phone scan: photos cannot tell the size. The eye holes and the mouth were deepened by hand to match the photos, so their depth is a guess. That breaks the rule for new models: replace it when `engine/scan.py` is finished. AR on a table is not tested on any phone yet.
- `big-bang`: 80 x 80 cm, made from one small image. It looks softer. Replace it with real photos.

## Photos

For each painting: 1 full photo straight in front, 4 close photos (one per quarter), and if possible 4 full photos with a lamp from the left, right, top and bottom without moving the phone. The engine uses `front.jpg` and the four `light-*.jpg` files.

The engine does not straighten photos or join the close ones yet. For the mask this was done by `tools/stitch_mask_example.py`. Its corner positions and file paths are written for that painting, so use it as a starting point.

## Decisions

- **Web page, not an app.** Collectors will not install an app to look at one painting.
- **No database for now.** A folder is enough for one artist. Add Supabase and an upload form when the gallery wants to add works without GitHub. The public pages must still be ready-made files, so that a QR code never opens a dead page.
- **Separate site.** We have no access to the artist's website. His agency only needs to add a link.
- **One permanent page per artwork.** It is used for the QR code, WhatsApp, Instagram and the catalogue.
- **Flutter only later,** and only for a private app for the artist or gallery.

## Next steps, in order

**1. Finish the demo**
- [ ] Confirm the latest mask page on an iPhone, beside the real painting
- [ ] Test full AR on one newer Android phone
- [ ] Add one large Big Bang from real photos
- [ ] Add an engine step that straightens the photo and joins the 4 close ones

**2. Get permission** (a person does this, not code)
- [ ] The artist or gallery agrees in writing to the photos, titles, contacts and use of the signature

**3. Make it ready for real visitors**
- [ ] Final web address, owned by the client. Do this before printing any QR code
- [ ] Hosting that allows business use. Check the terms: free plans, GitHub Pages included, can limit it
- [ ] Move original photos out of the public repository
- [ ] Pages in Italian and English. Most text is English only now
- [ ] Serve the fonts and `model-viewer` from our own site, not Google Fonts and jsDelivr
- [ ] Privacy page, and simple statistics without cookies: page opens, AR opens, WhatsApp taps
- [ ] Automatic checks for the engine: wrong size, missing photo, wall setting in the USDZ, QR code opens the right page
- [ ] Remove old test files: `gallery.html`, `animal-test.html`, `test-animal.*`, and the old `painting*.glb` files if nothing uses them
- [ ] Merge into `main` and publish from `main`

**4. Paid pilot**
- [ ] 5 to 10 artworks, QR cards with a short typed address under the code
- [ ] After the pilot, use the statistics to decide on Supabase and an upload form

## Before you publish

Ask before you push, merge, or add another person's photos. The site updates on every push that touches `engine/` or `artworks/`.

If `CLAUDE.local.md` exists, read it too. It holds private notes and must never be committed.
