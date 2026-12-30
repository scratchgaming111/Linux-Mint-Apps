# Sung Star Ratings (PC Extension & `.deb` Project)

Star rating extension for **[yappologistic/Sung](https://github.com/yappologistic/Sung)** modeled on **[brimell/spicetify-star-ratings](https://github.com/brimell/spicetify-star-ratings)**, styled in **TokyoNight-Sapphire** dark theme.

## Features

- **0.0–5.0 Star Scale** with toggleable **half-stars** (`0`, `0.5`, `1`, `1.5`, `2`, `2.5`, `3`, `3.5`, `4`, `4.5`, `5`)
- **Automatic `Rating` Folder in Sung** containing all rated playlists with cover art from `spicetify-star-ratings`
- **Exact 5-Minute Safeguard Window & Time-Weighted Averaging**:
  - Re-rating the same value within 5 minutes removes the rating
  - Re-rating a different value within 5 minutes replaces the rating
  - Re-rating after 5 minutes appends to history and computes a time-weighted canonical score
- **Weighted Random Playlist Generator** (linear or exponential weighting)
- **Built-in Discord RPC & Relay Status Panel** (Flatpak Discord ready)
- **CLI Support** for media keys/shortcuts (`--rate 4.5`, `--status`, `--sync`, `--weighted 25`)

## Build & Install

```bash
cd /home/linux/Project/linux-apps/sung-star-ratings
./build-deb.sh
sudo apt install ./dist/sung-star-ratings_1.0.0_all.deb
```

Launch **Sung Star Ratings** from your app menu (**Projects** / **Sound & Video**) or run `sung-star-ratings`.
