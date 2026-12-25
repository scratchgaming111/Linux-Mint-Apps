# Workspace Conventions

## Default Dark Theme Policy
All current and future desktop, CLI, and web projects in `/home/linux/Project` **must default to a dark theme** matching the system `TokyoNight-Sapphire` desktop theme:

- **PyQt6 / Qt apps**: Apply a dark stylesheet at startup (`QMainWindow`, `QWidget`, inputs, tables, headers, scrollbars, tabs, dialogs):
  - Window / base background: `#161822`
  - Sidebar / deeper surface: `#12141c`
  - Cards / GroupBoxes: `#1e2230` (border `#2d3348`)
  - Input fields / tables / lists: `#141722` (border `#333b54`)
  - Primary text: `#e2e8f0` (headings `#f8fafc`)
  - Muted / helper text: `#94a3b8`
  - Accents: `#7dcfff`, `#7aa2f7`
  - Status badges: dark translucent backgrounds (`#14332a`/`#4ade80` ok, `#362814`/`#fbbf24` warn, `#3a1922`/`#fb7185` error, `#172a45`/`#7dcfff` info)
- **GTK 3 / GTK 4 / libadwaita apps**: Rely on system theme variables (`@theme_base_color`, `@theme_fg_color`, `@borders`) and translucent `rgba(...)` badges with high-contrast text — never hardcode bright pastel/white backgrounds (`#ffffff`, `#f6f8fa`, `#e8f5e9`, etc.).
- **Web / Android / Wear OS apps**: Default to dark surfaces with light text and high-contrast accents.
