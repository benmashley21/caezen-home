# Security

## Reporting a vulnerability

Please report it privately. Do not open a public issue.

On the repository page, open the **Security** tab and choose **Report a vulnerability**. This uses GitHub's private
vulnerability reporting. Say what you found, how to reproduce it and which version you tested.

## What is in scope

Caezen Home runs on your own computer. These parts matter most:

- It reads Claude Code's sign-in file (`~/.claude/.credentials.json`) to show usage figures.
- It runs a local terminal over a WebSocket on `127.0.0.1`, protected by a token made for each launch.
- It runs `git`, `gh` and `claude` on your behalf.

Problems in these areas, or any way to make the app read, write or run something you did not ask for, are in scope.

## Supported versions

Only the latest `main` is supported. Fixes go there.
