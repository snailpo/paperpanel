# Quick Start Guide

## 1. Install the Addon

Copy the `CharacterLevelExporter` folder to your WoW Classic AddOns directory:
- **Linux**: `~/.wine/drive_c/Program Files (x86)/World of Warcraft/_classic_/Interface/AddOns/`
- Or wherever your WoW Classic installation is located

## 2. Configure Export Path

Launch WoW Classic and log in with any character. Then type in chat:

```
/cle setpath /home/snailpo/epaper_dashboard
```

(Adjust the path to match your actual dashboard directory)

## 3. Test the Addon

1. Log in with your first character - the addon will automatically track it
2. Type `/cle list` to see tracked characters
3. Type `/cle export` to manually export the data

## 4. Update Dashboard

Run the Python script to update your dashboard:

```bash
python3 /home/snailpo/epaper_dashboard/update_wow_characters.py
```

Then regenerate your dashboard:

```bash
python3 /home/snailpo/epaper_dashboard/task_manager.py
```

## 5. Automate (Optional)

Add to a cron job or script to automatically update:

```bash
# Add to crontab (runs every 5 minutes)
*/5 * * * * /usr/bin/python3 /home/snailpo/epaper_dashboard/update_wow_characters.py && /usr/bin/python3 /home/snailpo/epaper_dashboard/task_manager.py
```

## Troubleshooting

- **Addon not showing**: Check that the folder is in the correct AddOns directory and restart WoW
- **Path errors**: Make sure the path exists and is writable. Use `/cle setpath` again with the correct path
- **No characters**: Log in with at least one character, then use `/cle list` to verify
- **File not found**: The addon creates `wow_characters.json` in the specified directory. Check that file exists before running the Python script

