# Vendored browser files

| File | Source | Licence |
|------|--------|---------|
| `tailwind-3.4.17.js` | `https://cdn.tailwindcss.com/3.4.17` (Tailwind Play CDN build) | MIT |

The play CDN cannot be loaded with a Subresource Integrity hash, so it is served from here.
The file is unmodified:
`sha384-igm5BeiBt36UU4gqwWS7imYmelpTsZlQ45FZf+XBn9MuJbn4nQr7yx1yFydocC/K`

To upgrade, download the new version under a new file name, update `base.html` and
`profiles.html`, and update the hash above (`tests/test_frontend_assets.py` checks it).
