# Character Level Exporter - WoW Classic Addon

This addon tracks up to 3 World of Warcraft Classic characters and exports their levels to a JSON file that can be read by the dashboard system.

## Installation

1. Copy the `CharacterLevelExporter` folder to your WoW Classic AddOns directory:
   - **Windows**: `World of Warcraft\_classic_\Interface\AddOns\`
   - **Mac**: `World of Warcraft/_classic_/Interface/AddOns/`
   - **Linux**: `World of Warcraft/_classic_/Interface/AddOns/`

2. The folder structure should be:
   ```
   AddOns/
     CharacterLevelExporter/
       CharacterLevelExporter.toc
       CharacterLevelExporter.lua
   ```

3. Restart WoW Classic or use `/reload` to load the addon.

## Configuration

### Set Export Path

The addon needs to know where to write the JSON file. Set it using the in-game command:

```
/cle setpath C:\Users\YourName\epaper_dashboard
```

Or on Linux/Mac:
```
/cle setpath /home/snailpo/epaper_dashboard
```

**Important**: Use forward slashes on Linux/Mac, or the addon will convert them automatically.

### Automatic Tracking

The addon automatically tracks characters when you:
- Log in with a character
- Level up a character

It will track up to 3 characters. If you log in with a 4th character, it will replace the oldest one.

## Commands

- `/cle export` - Manually export character data to JSON file
- `/cle setpath <path>` - Set the export directory path
- `/cle list` - List all tracked characters
- `/cle clear` - Clear the character list
- `/cle help` - Show help message

## Output File

The addon creates a file called `wow_characters.json` in the specified export directory with this format:

```json
{
  "wow_characters": [
    {"name": "CharacterName1", "level": "60"},
    {"name": "CharacterName2", "level": "45"},
    {"name": "CharacterName3", "level": "30"}
  ]
}
```

## Integration with Dashboard

After the addon exports the data, run the Python script to update `tasks.json`:

```bash
python3 /home/snailpo/epaper_dashboard/update_wow_characters.py
```

Or add it to a cron job or automation script to run periodically.

## Troubleshooting

### Addon not loading
- Check that the folder is named exactly `CharacterLevelExporter`
- Verify the `.toc` file is present and named correctly
- Check the AddOns list in WoW (Character Selection screen → AddOns button)

### Export path issues
- Make sure the path exists and is writable
- On Windows, use backslashes or forward slashes (both work)
- On Linux/Mac, use forward slashes
- Check that you have write permissions to the directory

### File not updating
- The addon exports automatically when you log in or level up
- You can manually trigger export with `/cle export`
- Check the chat for error messages

### Characters not showing
- Make sure you've logged in with at least one character
- Use `/cle list` to see what characters are tracked
- The addon tracks up to 3 characters - if you have more, it keeps the 3 most recently seen

