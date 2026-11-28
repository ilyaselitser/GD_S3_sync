# Automated Google Drive to S3 Backup (Laptop & GitHub Actions)

Automated backup system that synchronizes Google Drive folders to Amazon S3 folders with:
- Pre- and post-backup file counts and sizes for every folder.
- Calculation of net transferred files and changes.
- Automated error and warning logging.
- Delivery of styled HTML and plain-text backup summary reports to your email.

---

## Your Configured Folders (`config.json`)

| Folder Name | Google Drive Source | Amazon S3 Destination |
| :--- | :--- | :--- |
| **Educational_materials** | `myGD:/Books/Educational_materials/` | `s3-books-uploader:iss-books/Educational_materials/` |
| **Photos_Ilya_BigDisk** | `myGD:/Photos/Илюша_BigDisk/` | `s3-photos-uploader:oi-photos/Ilya_Jr/` |

---

## Option 1: Running on Your Laptop

### 1. Setup Email Credentials (`.env`)
Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```
Edit `.env` with your email and SMTP password:
```env
SMTP_SERVER=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=your-email@gmail.com
SMTP_PASSWORD=your-16-char-app-password
REPORT_EMAIL_TO=your-email@gmail.com
```
*(If using Gmail, generate a 16-character [Google App Password](https://myaccount.google.com/apppasswords).)*

### 2. Run Manually

**Simulate backup first (Dry Run):**
```bash
./run_backup.sh --dry-run
```

**Execute real backup:**
```bash
./run_backup.sh
```

### 3. Schedule Daily Automatic Backup on Your Laptop (`cron`)
Open your crontab:
```bash
crontab -e
```
Add a line to run the backup every day (e.g., at 10:00 AM):
```cron
0 10 * * * /home/iss/Projects/GD_S3_sync/run_backup.sh >> /home/iss/Projects/GD_S3_sync/cron_backup.log 2>&1
```

---

## Option 2: Running Automatically via GitHub Actions (Cloud)

If you don't want to keep your laptop running, you can push this repo to a private GitHub repository:

1. **Push to GitHub:**
   ```bash
   git remote add origin https://github.com/<your-username>/<your-repo-name>.git
   git push -u origin main
   ```
2. **Add GitHub Secrets** (under **Settings** > **Secrets and variables** > **Actions**):
   - `RCLONE_CONFIG`: Contents of `~/.config/rclone/rclone.conf`
   - `SMTP_SERVER`: `smtp.gmail.com`
   - `SMTP_PORT`: `587`
   - `SMTP_USERNAME`: `your-email@gmail.com`
   - `SMTP_PASSWORD`: Your App Password
   - `REPORT_EMAIL_TO`: `your-email@gmail.com`

---

## How It Replaces Manual Commands

Instead of running these commands by hand:
```bash
# Manual counting
rclone ls myGD:/Books/Educational_materials/ | wc -l
aws s3 ls iss-books/Educational_materials --recursive --summarize | grep "Total Objects:"

# Manual sync
rclone sync myGD:/Books/Educational_materials/ s3-books-uploader:iss-books/Educational_materials/
```

`backup.py` automates the entire process:
1. Runs `rclone size --json` before and after sync on both Drive and S3 (much faster than `rclone ls | wc -l`).
2. Syncs the folders while streaming logs.
3. Automatically computes file differences.
4. Generates a summary table and sends the email report.
