"""Finestra del .dmg, letta da dmgbuild: contenuto, sfondo e posizioni."""

app = defines["app"]  # noqa: F821 (lo passa dmgbuild)
qui = defines["qui"]  # noqa: F821

files = [app, f"{qui}/LEGGIMI.txt", f"{qui}/Installa chat AI.command"]
symlinks = {"Applicazioni": "/Applications"}
icon = f"{app}/Contents/Resources/logo.icns"
background = defines["sfondo"]  # noqa: F821
format = "UDZO"

default_view = "icon-view"
show_toolbar = show_status_bar = show_sidebar = show_pathbar = False
show_tab_view = False
# L'altezza comprende la barra del titolo.
window_rect = ((240, 180), (660, 528))
icon_size = 88
text_size = 12
# Gli stessi centri disegnati in sfondo.py.
icon_locations = {
    "FG DJ STUDIO.app": (175, 166),
    "Applicazioni": (485, 166),
    "Installa chat AI.command": (175, 358),
    "LEGGIMI.txt": (485, 358),
}
