# taj
main repo

## GrabDeck

A download manager with a grab handle on every web page.

### Start it (Windows)

1. Install [Python](https://www.python.org/downloads/) 3.10 or newer.
2. Double-click `start.bat`. The first start takes a few minutes. On macOS or Linux, run `./start.sh`.
3. In Chrome or Edge, open `chrome://extensions`, switch on **Developer mode**, click **Load unpacked** and choose the `extension` folder.

### Use it

- **Grab handle:** the green tab on the right edge of any page. Click it to pick files or download the page's video. Drag it up or down to move it.
- **Browser downloads** go to GrabDeck automatically. Switch this off, or hide the handle on one site, from the extension's icon.
- **Right-click** a link and choose *Download with GrabDeck*.
- **Tonight** holds a download until the hours set in Settings. The app must be running then.

Files are sorted into folders under `Downloads/GrabDeck`. Change the folders and add your own rules in Settings.

### Limits

- Copy-protected (DRM) video, such as Netflix, cannot be downloaded.
- Video pages that need a login are not supported yet. Ordinary files behind a login work through the extension.
- If a site forbids downloading, or the content is not yours, permission is your responsibility.
- Video sites change often. `start.bat` updates the video library ([yt-dlp](https://github.com/yt-dlp/yt-dlp)) at every start.

### Tests

`python -m unittest discover tests`
