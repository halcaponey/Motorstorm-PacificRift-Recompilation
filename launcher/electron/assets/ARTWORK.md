# Launcher artwork

RiftFoundry uses an original angular RF monogram with a forge-orange accent.
`icon.svg` is the editable master for both the launcher and game icon exports.

The launcher and game icons (`icon.svg`, `game.svg`) and the landscape
(`../ui/rift-landscape.svg`) are independent geometric vector drawings created
for this project. They contain no extracted game textures, logos, thumbnails,
screenshots, firmware data, or third-party illustration assets.

The SVG files are the editable originals. The PNG files are 512-pixel raster
exports; the ICO files contain 16, 24, 32, 48, 64, 128 and 256-pixel versions.
The interface uses locally installed system fonts; it does not ship a font.

`icon.*` identifies the launcher. `game.*` identifies the game window and its
Windows executable. The installer applies only icon resources through
`service/game_icon.ps1`; the game reads `game.ico` beside its executable.
