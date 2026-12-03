# Changelog

## 6.0 (first public version, named TernDeck)
- New name and logo (earlier versions were called Local Model Panel; your settings and saved chats are copied on the first run).
- Loading animation and loading steps while the model starts. Animations can be turned off.
- Pop-ups inside the app, and optional Windows notifications (experimental).
- Health page checks your PC and says Good, May be slow or Not supported.
- Speed test button (3 runs, reply and prompt speed, copyable result).
- Claude Code: the compact setting was wrong in v5 (it made Claude Code compact too early); fixed.
  New button writes `.claude\settings.local.json` for a folder, and a warning shows when Claude Code's
  own settings send it to another address.
- Copy buttons have a Windows backup, so they work even when the window is not focused.
- Report button hides the API key and the Windows user folder.
- Demo mode (`TERNDECK_DEMO=1`) for screenshots.

## 5.0 (as Local Model Panel)
- One window with Chat, Model, Agents, Health, Logs and Downloads.
- Test connection, context used bar, keep awake, close with the app, MTP switch (off by default).
