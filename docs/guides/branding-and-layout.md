# Guide: make the app look like yours

Name, icon, colours, which pages appear and the defaults a new user starts
with. None of this needs code: it is all in `project.json` and a few
resource files.

![The app started with the Acme profile from this guide: new name and subtitle, orange accent, and seven pages](../images/guide-branding.png)

*The same code started with the profile in [section 6](#6-several-looks-from-one-code-base): renamed, orange accent, seven pages including a plugin page.*

| Change | Where |
|---|---|
| Name, subtitle, organisation, About box | `project.json` |
| Icon | an image file + `project.json → icon` |
| Colours | `project.json → theme` |
| Pages, order, start page | `project.json → pages`, `start_page` |
| One user's sidebar order, hidden pages, sidebar on/off | **View > Sidebar** (saved per user) |
| Default settings for new machines | `resources/default_config.json` |
| Per-machine settings | `data/config.json`, edited in **Settings** (not committed) |

Restart the app after each change. `python main.py --smoke-test` checks that
the profile loads and every page opens.

---

## 1. Name

```json
"app_name": "Acme Gateway Bench",
"app_subtitle": "production test",
"organization": "Acme"
```

* `app_name` is the window title and the navigation heading.
* `app_subtitle` is the small line under it.
* `organization` with `app_name` identifies the app to the OS: window
  positions are saved under it, and on Windows the taskbar groups by it.

**Help > About** reads three more keys:

```json
"version": "1.10.0",
"description": "Inspect memory, registers and sensors on our gateway boards.",
"developer": "Acme Test Engineering"
```

It shows the icon, name, version, description, developer (the row is hidden
when empty), the Python and Qt versions and the log folder, with an **Open Log
Folder** button.

Also change, if you publish or package the project:

* `name` in `pyproject.toml`;
* the title and introduction of `README.md`;
* `<title>` inside `resources/icons/app.svg` if you keep that file.

## 2. Icon

1. Put your file in `resources/icons/`, for example `acme.svg`. `.svg`,
   `.png` and `.ico` work; SVG stays sharp at every size. For PNG use at
   least 256×256.
2. Point `project.json` at it:

   ```json
   "icon": "resources/icons/acme.svg"
   ```

The path is relative to the project root. An empty string uses Qt's default
icon. A missing file is logged and the app starts without it.

To edit the shipped icon instead, open `resources/icons/app.svg` in any text
editor: the colours are the theme's (`#1a2029` tile, `#3d8bfd` chip, `#2fbf71`
trace) and can be changed to match your theme.

## 3. Colours

Override only the colours you want; the rest keep their defaults.

```json
"theme": {
  "accent": "#ff8a00",
  "accent_dim": "#8a4b00",
  "background": "#101418"
}
```

| Key | Used for | Default |
|---|---|---|
| `background` | Window background | `#14181e` |
| `panel` | Navigation, panels, table backgrounds | `#1a2029` |
| `input` | Inputs, table headers, raised areas | `#212935` |
| `border` | Borders and separators | `#2e3846` |
| `text` | Normal text | `#d6dde6` |
| `text_dim` | Secondary text | `#8b97a7` |
| `accent` | Primary buttons, selection, focus | `#3d8bfd` |
| `accent_dim` | Selected rows, hover | `#24538f` |
| `ok` | Connected, passed | `#2fbf71` |
| `warning` | Warnings, timeouts | `#e0a526` |
| `error` | Errors, failed, invalid fields | `#e5484d` |
| `rx` / `tx` | Received / sent traffic in the monitors | `#5fb3ff` / `#f0a35e` |

Colours are `#rrggbb`. An unknown key or invalid colour stops start-up with
a message naming it.

**Dark, light or system.** Each user picks a theme with **View > Theme**
(*Dark*, *Light*, *System (follow the OS)*) or on the **Settings** page. It
switches at once and is saved as `ui_theme` in `data/config.json`. *System*
follows the operating system's light/dark setting, also when it changes
while the app runs. Set the default for new machines in
`resources/default_config.json` (`"ui_theme": "dark"`).

`project.json → theme` overrides apply on top of both palettes. Keep them to
colours that work on both (usually just `accent`). Overriding `background` or
`text` makes the light theme unreadable. The defaults in the table above are
the dark palette; the light palette is in `app/ui/styles/theme.py`
(`PALETTES["light"]`).

In your own pages, use `theme.OK`, `theme.ERROR`, `theme.ACCENT`, … from
`app.ui.styles.theme` when you draw, so they follow these settings and the
theme switch. Read them when you draw, not once at import: for a colour
table at the top of a module, use `theme.LiveColors({"passed": "OK"})`. A
`refresh()` method on your page is called after a theme switch, so inline
colours set there are redrawn too

([custom page guide](custom-page.md#4-widgets-and-styles-that-match-the-app)).

## 4. Pages

```json
"pages": ["workflow", "devices", "packet_monitor", "calibration", "database", "logs", "settings"],
"start_page": "workflow"
```

* Order in the list is order in the navigation.
* A built-in page not in the list is hidden. Its code stays, and putting the
  key back restores it.
* Plugin pages not in the list are added at the end. To hide a plugin page,
  remove it from `plugins` instead.
* Leave out `pages` entirely to show every page.

Built-in keys: `workflow`, `dashboard`, `devices`, `connections`,
`packet_monitor`, `test_bench`, `porting`, `database`, `logs`, `settings`.

Typical cuts:

| Project | Pages |
|---|---|
| Production test station | `workflow`, `devices`, `logs`, `settings` |
| Protocol bring-up | `connections`, `packet_monitor`, `test_bench`, `database`, `logs`, `settings` |
| C porting only | `porting`, `test_bench`, `logs`, `settings` |

### Each user's own arrangement

`pages` sets what the project ships. Each user can then rearrange their own
sidebar without editing `project.json`:

* **View > Sidebar > Show sidebar** (`Ctrl+B`) hides or shows the sidebar.
  Pages stay reachable from the **View** menu (`Ctrl+1` … `Ctrl+9`).
* **View > Sidebar > Arrange pages…** opens a checklist of the pages. Drag a
  page, or use **Up** / **Down**, to reorder it. Untick a page to hide it.
  At least one page must stay visible.
* **View > Sidebar > Reset to default order** goes back to `project.json`.

The choice is saved with the window layout (per user, under `organization`
and `app_name`), not in `project.json`. A page added to the project later
appears at the end of a saved arrangement.

To delete a feature's code rather than hide it, follow
[TEMPLATE.md, section 6](../../TEMPLATE.md#6-remove-a-features-code-entirely).

## 5. Default settings

`resources/default_config.json` holds the settings every machine starts
with. A key missing from a machine's `data/config.json` falls back to it.
Useful keys to preset for your users:

| Key | Default | Meaning |
|---|---|---|
| `database_path` | `data/workbench.db` | Application database |
| `reports_dir` | `data/reports` | Where session reports are saved |
| `workflow_server_host` / `workflow_server_port` | `0.0.0.0` / `5000` | Session Workflow server address |
| `workflow_server_transport` | `tcp_server` | `tcp_server` or `udp_server` |
| `workflow_server_framing` | `{"type": "raw"}` | See [framing](device-operations.md#1-choose-the-framing) |
| `default_timeout_ms` | `5000` | Network timeouts |
| `log_level` | `INFO` | `DEBUG` for more detail |

Each machine's own changes (made in **Settings** or by the workflow) go to
`data/config.json`, which is git-ignored. Saving writes every setting there,
so a machine that has saved once no longer picks up later changes to the
defaults. Delete its `data/config.json` to start from the defaults again.

## 6. Several looks from one code base

Keep one profile per product or customer and choose one at start-up. The
screenshot at the top of this guide is this profile:

```json
{
  "app_name": "Acme Gateway Bench",
  "app_subtitle": "production test",
  "organization": "Acme",
  "icon": "resources/icons/app.svg",
  "pages": ["workflow", "devices", "packet_monitor", "calibration", "database", "logs", "settings"],
  "start_page": "workflow",
  "plugins": ["plugins.calibration", "plugins.led_protocol"],
  "sql_dirs": ["sql"],
  "theme": {"accent": "#ff8a00", "accent_dim": "#8a4b00", "background": "#101418"}
}
```

`calibration` and `led_protocol` are the plugins from the
[database page](database-page.md) and [decoder](protocol-decoder.md) guides.

```bash
python main.py --project profiles/acme.json
# or set EWB_PROJECT=profiles/acme.json
```

Each profile is a complete `project.json` (name, icon, theme, pages,
plugins). Paths inside it are relative to the project root.
