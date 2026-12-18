# Busy Season Bingo: one-time setup (about 30 minutes)

After this, the game runs itself. No daily emails or screenshots.

## 1. Make the sign-up Google Form
1. Create a Google Form with three required questions:
   - **Your name** (short answer)
   - **What do you need?** (multiple choice) with exactly these options:
     `Join the game` and `New card for next round`
   - **Secret word** (short answer). Add the description: "You'll use this with your
     email to open your card. Don't use a real password." (Not case-sensitive.)
2. Go to Settings > Responses: turn on **Collect email addresses = Verified**, and
   turn on **Restrict to users in Johnson Lambert**.
3. Go to Responses > **Link to Sheets** to create the response sheet.
4. In that sheet, choose File > Share > **Publish to web**, pick the response tab and
   **Comma-separated values (.csv)**, then click Publish. Copy the link.
   (Keep this link private. Only the robot needs it.)

## 2. Put these files on GitHub
1. Create a new **public** repository, for example `busy-season-bingo`.
2. Upload everything in this folder, including the hidden `.github` folder.
3. Open `config.json`, paste your Google Form's share link into `form_url`, and adjust
   the dates, prize or `weekdays_only` if you want.

## 3. Give the robot its secrets
Go to the repo's Settings > Secrets and variables > Actions.
- **Secrets** tab > New repository secret:
  - `SHEET_CSV_URL` = the CSV link from step 1.4
  - `ROBOT_KEY` = any long random phrase. The robot uses it to lock its own records.
    Never change it mid-season (the robot would lose track of everyone).
- **Variables** tab > New repository variable:
  - `ALLOWED_EMAIL_DOMAIN` = `johnsonlambert.com`

## 4. Turn on the website
Go to Settings > Pages > Source: **Deploy from a branch** > `main` / `(root)` > Save.
Your site will be at `https://<your-github-username>.github.io/busy-season-bingo/`.
Share that link plus the Google Form link with everyone.

## 5. Test it
Fill out your own form, then go to the **Actions** tab > Bingo robot > **Run workflow**.
In a minute your name and card should show up on the site.

## How it runs
- **Every hour:** new sign-ups get a unique card (one per email; no duplicates).
- **Every weekday after 6am ET (Jan 1 to Jun 30):** one new number is drawn.
- **Players** tap squares to mark their own cards and press BINGO! to check them.
- **When someone has bingo:** the robot confirms it, pauses drawing, shows "Steph is
  verifying" on the site, and opens a GitHub issue (GitHub emails you).
- **You verify the winner:**
  - Still works here? **Close the issue.** The next round starts the next weekday morning.
  - Left the firm? Delete their rows from the sign-up sheet, then close the issue as
    "not planned". Their win is removed within the hour. If someone else also had bingo,
    you get a new issue for them. Otherwise the round continues with the same numbers.
- **Next round:** starts only after you approve. Everyone keeps their card,
  except people who submitted "New card for next round". They get a fresh, unique card.
  (New cards are never swapped in mid-round.)
- **Printing or saving a card:** on the site, open your card, then **Print card** or
  **Download card**. The download is a single file people can open any time to tap and
  mark. If they get a new card later, they just download again.

## Privacy
- Cards are private. Each card is locked (encrypted) and opens only with that player's
  email plus their secret word. Nobody can browse other people's cards, including on GitHub.
- Emails and secret words are never published. Only the number of players and winners'
  names appear on the site.
- Forgot your secret word? Fill out the form again ("Join the game") with a new one.
  You keep the same card.

## Removing a player (e.g., they leave the firm)
Delete all of that person's rows from the sign-up Google Sheet. Within the hour the robot
removes their card. Past winners stay in the Hall of Fame.
Safety: if a lot of rows disappear at once (more than 3, or a quarter of players), the robot
removes nobody and writes a warning in that run's log on the Actions tab.

## Good to know
- Marks are saved in each person's browser. If someone switches computers, they re-mark
  their card from the "Numbers called" board.
- GitHub's hourly schedule can run a few minutes late. That's normal.
- To start a fresh season: delete `data/robot.dat`, reset `data/state.json` to `{}`,
  and update the dates in `config.json`.
