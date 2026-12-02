# 01 – Repo skeleton

## What it does

Sets up the repository: the folder layout from `SPEC.md` §10, the files that keep secrets and build
output out of git, and example config files that show what each person has to fill in locally. No code
runs yet.

## How it works

1. `SPEC.md`, `PLAN.md`: the specification and the step order.
2. `.gitignore`: ignores secrets (`.env`, `firmware/sdkconfig.defaults.local`), Python caches, the
   ESP-IDF `build/` folder and generated `sdkconfig`, recorded data and LaTeX build files.
3. `.gitattributes`: stores every text file with LF line endings, even when committed from Windows.
4. `.env.example`: broker, InfluxDB and Grafana settings for Docker and the Python services.
5. `firmware/sdkconfig.defaults.local.example`: Wi-Fi network, broker address and device id for the
   ESP32.
6. One `README.md` per folder saying what goes there and in which step.

## Why it is built this way

- **Secrets never enter git.** Once a password is pushed it stays in the history. Committing only
  `.example` files shows the shape of the config without the values.
- **`sdkconfig.defaults` instead of `sdkconfig`.** ESP-IDF generates the full `sdkconfig` (hundreds of
  lines) from the defaults files. Committing only the defaults keeps diffs small and readable; the local
  file layers our private values on top.
- **LF line endings.** Mosquitto and the Docker containers run Linux, where a CRLF at the end of a
  config or script line can break parsing. `.gitattributes` fixes this for the whole team, unlike a
  personal git setting.
- **Layout follows the architecture.** Each folder is one block of the pipeline (edge, transport,
  storage, consumers), so the report's architecture section maps directly onto the repo.

## Exam questions

1. *Where is the Wi-Fi password stored, and why isn't it in the repo?*
   In `firmware/sdkconfig.defaults.local`, which is git-ignored. The repo has an `.example` with
   placeholders, so the password never enters the git history.
2. *Why is the generated `sdkconfig` not committed?*
   It's produced by `idf.py` from the defaults files. Committing the small defaults file is enough to
   rebuild it and keeps changes reviewable.
3. *How does the backend find the broker and the database?*
   From environment variables in `.env`, which Docker Compose and the Python services both read.
4. *Why does every service share `backend/common/`?*
   The MQTT topics and payloads are the contract between the firmware and the backend. Keeping them
   in one place means one definition to change and test.

## Try it

Copy `.env.example` to `.env`, then run `git status`. The new file should not appear, because
`.gitignore` hides it. Then remove the `.env` line from `.gitignore` and run `git status` again to see
it appear (put the line back afterwards).
