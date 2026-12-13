# CartZ Studio (`CARTZ1`)

Cross-console binary cartridge container (`32B` header, trailing padding trim, N64 endian normalization, `CRC32` + `FNV-1a` verification).

## Usage
- `python3 cartz.py pack game.z64 -o game.cartz`
- `python3 cartz.py unpack game.cartz -o game.z64`
- `python3 cartz.py info game.cartz`
- `python3 -m http.server 8092` (opens `index.html` Codec Studio)
