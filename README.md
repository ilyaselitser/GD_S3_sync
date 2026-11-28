# Automated Google Drive to S3 Backup with GitHub Actions

This repository provides an automated, scheduled cloud backup system that syncs Google Drive folders to Amazon S3 folders daily using `rclone` and GitHub Actions.

After each backup, it automatically sends a detailed status report to your email with:
- The number of files and total size in each Google Drive folder **before and after** backup.
- The number of files and total size in each Amazon S3 folder **before and after** backup (with net file count difference).
- Backup outcome (Success / Warning / Failure), execution duration, and full logs of any warnings or errors encountered.

---

## Architecture & How It Works

```
GitHub Actions (Scheduled Daily Cron)
        │
        ├── 1. Install & configure rclone using secret RCLONE_CONFIG
        ├── 2. Query pre-backup file stats on Drive & S3 (rclone size)
        ├── 3. Execute rclone sync for each configured folder pair
        ├── 4. Query post-backup file stats on Drive & S3
        ├── 5. Parse logs for errors, warnings, and transfers
        └── 6. Send styled HTML + text report via SMTP
```

---

## Setup Instructions

### Step 1: Create a Private GitHub Repository
1. Go to [GitHub New Repository](https://github.com/new).
2. Choose **Private** (to keep your backup configs and folder names private).
3. Clone or push this repository to GitHub:
   ```bash
   git init
   git add .
   git commit -m "Initial commit for Google Drive to S3 backup"
   git branch -M main
   git remote add origin https://github.com/<your-username>/<your-repo-name>.git
   git push -u origin main
   ```

---

### Step 2: Configure Folder Mappings (`config.json`)
Edit `config.json` in this repository to list the folders you want to sync:

```json
{
  "mode": "sync",
  "default_rclone_flags": [
    "--fast-list",
    "--transfers=4",
    "--checkers=8",
    "--stats-one-line",
    "--stats=30s"
  ],
  "folders": [
    {
      "name": "Documents",
      "drive_path": "gdrive:Documents",
      "s3_path": "s3:my-backup-bucket/Documents",
      "enabled": true
    },
    {
      "name": "Photos",
      "drive_path": "gdrive:Photos",
      "s3_path": "s3:my-backup-bucket/Photos",
      "enabled": true
    }
  ]
}
```

*Note: Replace `gdrive` and `s3` with whatever remote names you configured in your `rclone.conf`.*

---

### Step 3: Get Your `rclone.conf` from Your Laptop
On your laptop (where rclone is already configured and working with Google Drive and S3), find your configuration file:

```bash
rclone config file
```
This prints the path to your config file (typically `~/.config/rclone/rclone.conf` on Linux/macOS or `%APPDATA%/rclone/rclone.conf` on Windows).

Copy the entire content of that file.

---

### Step 4: Add GitHub Secrets
In your GitHub repository:
1. Navigate to **Settings** > **Secrets and variables** > **Actions**.
2. Click **New repository secret** and add the following:

| Secret Name | Description | Example Value |
| :--- | :--- | :--- |
| `RCLONE_CONFIG` | Full contents of your `rclone.conf` file | *(paste file contents)* |
| `SMTP_SERVER` | SMTP host for email delivery | `smtp.gmail.com` |
| `SMTP_PORT` | SMTP port | `587` (or `465` for SSL) |
| `SMTP_USERNAME` | Your email address or SMTP username | `your-email@gmail.com` |
| `SMTP_PASSWORD` | App password (not your normal password) | `abcd efgh ijkl mnop` |
| `REPORT_EMAIL_TO` | Email address(es) to receive the report | `your-email@gmail.com` |
| `REPORT_EMAIL_FROM` | *(Optional)* Sender display address | `your-email@gmail.com` |
| `SMTP_USE_SSL` | *(Optional)* Use SSL (set `true` for port 465) | `false` |

> [!TIP]
> **Using Gmail:** Generate a 16-character **App Password** by visiting [Google Account App Passwords](https://myaccount.google.com/apppasswords) (requires 2-Step Verification). Use this App Password as `SMTP_PASSWORD`.

---

### Step 5: Prevent Google Drive Token Expiry
If you set up Google Drive in `rclone` using your own Google Cloud Client ID:
* Open [Google Cloud Console](https://console.cloud.google.com/) -> **APIs & Services** -> **OAuth consent screen**.
* Make sure the **Publishing status** is set to **In production** (not "Testing").
* *Why?* Apps in "Testing" have refresh tokens that expire after **7 days**, which would stop automated backups. Setting it to "In production" ensures the refresh token lasts indefinitely.

---

### Step 6: Test Manually (On-Demand Run)
1. In your GitHub repository, click on the **Actions** tab.
2. Select **Daily Google Drive to S3 Backup** from the left sidebar.
3. Click **Run workflow**:
   - Check **Dry Run** first if you want to test without actually transferring files.
   - Click the green **Run workflow** button.
4. Watch the step-by-step progress and check your email inbox for the backup report!

---

## Adjusting the Daily Schedule
By default, the workflow runs every day at `02:00 UTC`. To change the schedule, edit the cron expression in [`.github/workflows/backup.yml`](.github/workflows/backup.yml):

```yaml
on:
  schedule:
    - cron: '0 4 * * *' # Example: 04:00 UTC
```

---

## Troubleshooting & Logs
- If a backup fails, the email report will contain the error details.
- Full rclone log files are also uploaded as workflow artifacts on GitHub Actions. You can download and inspect them under the **Summary** tab of each workflow run (retained for 14 days).
