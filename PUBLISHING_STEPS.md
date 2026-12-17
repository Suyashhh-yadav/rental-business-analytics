# Publishing to GitHub

## 1. Create the empty public repository

On GitHub, create a new repository with:

- **Repository name:** `rental-business-analytics`
- **Visibility:** Public
- Do not initialise it with a README, `.gitignore` or licence; these are already included in this project folder.

## 2. Extract the project ZIP

Extract `Rental_Business_Analytics_Public_Repository.zip`. The extracted folder should be named `Rental_Business_Analytics` and should contain `README.md`, `CASE_STUDY.md`, `Data/`, `NoteBooks/` and `Dashboard_Automation_Workflow/` at its root.

## 3. Initialise Git from the project root

Open CMD or PowerShell in the extracted `Rental_Business_Analytics` folder and run:

```cmd
git init
git branch -M main
git status
```

Review the file list. It should not contain the original assessment brief, the submitted assessment report, logs, generated outputs, cache folders or credentials.

Then stage and review:

```cmd
git add .
git status
```

Commit:

```cmd
git commit -m "Publish rental business analytics project"
```

## 4. Connect and push

Replace the URL below with the HTTPS URL shown by your new GitHub repository:

```cmd
git remote add origin https://github.com/<your-username>/rental-business-analytics.git
git push -u origin main
```

## 5. Verify the public repository

After pushing, check:

- README renders and the architecture diagram appears.
- Four notebooks are visible.
- `Dashboard_Automation_Workflow/` contains the dashboard, source modules, tests and runbook.
- Synthetic datasets are present.
- No original company name, assessment brief or submitted report is present.
- The repository has no unexpected secrets or machine-specific paths.

The Streamlit application is a local app; pushing the repository does not deploy it as a hosted dashboard. The portfolio case-study page can link to the source repository and present the prepared static charts.

## 6. Next: add the case study to the portfolio

After the repository is public, copy its URL. The next website change should add a featured project card and a dedicated case-study page under the neutral name **Rental Business Analytics**. Use the same synthetic-data disclosure and avoid describing scenario estimates as realised impact.
