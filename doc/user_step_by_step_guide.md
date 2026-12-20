# Ansible Lighthouse — Step-by-Step User Guide

This guide is for end users who want to use the app through the web UI.

---

## 1) Sign in

1. Open the app URL in your browser (for example `http://localhost:5000`).
2. Enter your username and password.
3. Click **Login**.

---

## 2) Configure your profile

1. Click your user menu in the sidebar.
2. Open **Profile**.
3. (Optional) Select your preferred theme (**Dark** or **Light**) and click **Save**.
4. (Optional) Generate or regenerate your API token if you need REST API access.

---

## 3) Create a Project (Git source)

1. Go to **Projects**.
2. Click **New Project**.
3. Fill in:
   - **Name**
   - **Git URL**
   - **Branch** (for example `main`)
4. Save the project.
5. Click **Sync** to clone/pull the repository.
6. Wait for project status to show successful sync.

---

## 4) Create an Inventory

1. Go to **Inventories**.
2. Click **New Inventory**.
3. Add inventory content in INI format (hosts/groups).
4. Save.

Example:

```ini
[web]
web01 ansible_host=10.10.10.11
web02 ansible_host=10.10.10.12
```

---

## 5) Create Credentials

1. Go to **Credentials**.
2. Click **New Credential**.
3. Select the credential type (SSH key, username/password, vault, etc.).
4. Enter required secret values.
5. Save.

> Secrets are stored encrypted by the app.

---

## 6) Create a Job Template

1. Go to **Templates**.
2. Click **New Template**.
3. Select:
   - **Project**
   - **Playbook**
   - **Inventory**
   - **Credential** (if required)
4. (Optional) Add **Extra Vars** as valid JSON.
5. Save.

---

## 7) Run a Job

1. In **Templates**, click the **Launch** (play) button for a template.
2. You are redirected to the job details page.
3. Watch live output in real time.
4. Wait for final status: **success**, **failed**, or **cancelled**.

---

## 8) Review Job History

1. Open **Jobs**.
2. Use filters/search to find previous executions.
3. Open a job to inspect:
   - Full output
   - Exit code
   - Start/finish timestamps
   - User who launched it

---

## 9) Create Schedules (automatic runs)

1. Go to **Schedules**.
2. Click **New Schedule**.
3. Select a template and set a cron expression.
4. Save and enable the schedule.
5. Scheduled runs will appear in **Jobs**.

---

## 10) Use Workflows (multi-step automation)

1. Go to **Workflows**.
2. Click **New Workflow**.
3. Add steps and select templates for each step.
4. Define success/failure flow between steps.
5. Save and launch the workflow.
6. Track workflow run status and step-by-step execution in workflow run details.

---

## 11) Configure Notifications

1. Go to **Notifications**.
2. Create email or webhook notifications.
3. Attach notifications to job templates (or workflow-related jobs).
4. Validate that messages are sent on job completion/failure.

---

## 12) Backup and Restore settings (operators)

1. Open **Profile**.
2. In **App Settings Backup**, click **Download Backup JSON**.
3. To restore, upload a previously exported backup JSON and click **Restore Backup**.

> Backup files contain sensitive credential data. Store them securely.

---

## 13) Optional: REST API usage

1. Get a JWT token from `/api/v1/auth/token`.
2. Use `Authorization: Bearer <token>` for API calls.
3. Use your Profile API token only where supported by your environment/tools.

---

## 14) Troubleshooting quick checks

1. Project sync fails:
   - Verify Git URL/branch and repository access.
2. Job fails immediately:
   - Verify inventory, credential, and playbook path.
3. No live output:
   - Ensure the web service and worker services are running.
4. Scheduled jobs do not run:
   - Verify scheduler/beat service is running and cron expression is valid.

