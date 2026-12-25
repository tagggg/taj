# taj
main repo

## GrabDeck

A download manager with a grab handle on every web page.

### Start it (Windows)

1. Double-click `GrabDeck.exe`. Nothing else is needed. It opens in your browser after a few seconds.
2. Click **Grab handle** in GrabDeck and follow the four steps to add it to Chrome or Edge.

Windows may warn about an unknown publisher because the file is not signed: choose **More info**, then **Run anyway**.
Click **Quit** in GrabDeck to stop it.

To get the exe, open the latest *Windows exe* run under this repository's **Actions** tab and download `GrabDeck-windows`.

To run from source instead, install [Python](https://www.python.org/downloads/) 3.10 or newer and use `start.bat`, or `./start.sh` on macOS and Linux.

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
- Video sites change often. GrabDeck fetches updates to its video library ([yt-dlp](https://github.com/yt-dlp/yt-dlp)) at start and uses them from the next start.

### Tests

`python -m unittest discover tests`
