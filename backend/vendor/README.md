# Vendored dependencies

`ytmusicapi/` is [ytmusicapi](https://github.com/sigma67/ytmusicapi) 1.12.4 (MIT, see `ytmusicapi/LICENSE`), bundled
so the plugin installs with a single `omarchy plugin add` and no extra setup step. Its only dependency, `requests`,
already ships with Omarchy (yt-dlp depends on it).

One change from upstream: `ytmusicapi/setup.py`, the interactive account-login helper, is removed along with its import
in `ytmusicapi/__init__.py`. This plugin never signs in, and the Omarchy marketplace treats any setup-named file as an
installer. Only the English translations in `ytmusicapi/locales/en` are kept, since the plugin always uses English
(ytmusicapi fails to start without the folder for its configured language). Everything else is unmodified.

`ytm.py` appends this folder to the end of `sys.path`, so a system-wide `python-ytmusicapi` takes precedence when
present. To update: replace `ytmusicapi/` with the package folder from the new release, drop `__pycache__` folders, and
repeat the `setup.py` and non-English `locales/` removals above.
