```
python -m tools.emoji_sync detect                  # checks emoji manifest
python -m tools.emoji_sync export DIR [names...]   # write the processed 128x128 PNGs to local dir
python -m tools.emoji_sync status                  # detect but better
python -m tools.emoji_sync sync                    # upload everything missing
python -m tools.emoji_sync rewrite-ids             # rewrite hardcoded ids in source to new emojis
```