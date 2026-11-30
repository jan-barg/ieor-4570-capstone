# Stringer

Stringer turns a breaking news event into a 60-second vertical news video. The video shows how two opposing
sides of the press cover the story, and every line in it points back to the articles it came from.

You pick a live event from the Monitor the Situation feed and confirm, and a chain of agents does the rest.
One agent decides what the story's two sides are, and the searches look for coverage from each. A filter drops
articles about other stories. The pipeline then picks a balanced set, reads every article and merges what they
say into claims. A fact check tests each claim against the articles. The writer drafts a script in which every
line cites the claims it rests on, and the last step records the narration and draws the video. Each video comes
with receipts: the outlets on each side, how each side tells the story, and each claim with its verdict. When too
little survives the fact check, the run stops with "no video" and gives the reason instead of making a video it
can't back up.

**Live site: https://stringer-web-gbekzxdiya-ue.a.run.app**

Sign in with your Columbia Google account (`@columbia.edu`, LionMail). Other accounts can't get in.
The whole site can make 10 new videos a day, with at most 3 per person per hour and 3 in progress at once.
A run stops by itself at $5; a real video costs about $0.16 to $0.30. The design write-up is in [DESIGN.md](DESIGN.md).

## Three tasks for graders

### 1. Watch a finished video and check its receipts (about 2 minutes)

1. Open the site and sign in with your Columbia account.
2. Click **Front page** in the top bar.
3. The top video on the **Hot** tab starts playing. Click **Sound on**.
4. Click **Receipts**. On a desktop they also show in the right-hand column.

**Expected:** a 60-second vertical video with a narrator, captions, maps and the outlets' names on screen. The
receipts have four parts:
- **How each side tells it** names the two sides by their outlets.
- **Where this came from** lists the articles that were read, by side.
- **Claims checked** shows each claim the video uses, with its verdict.
- **Tags** lists the story's tags.

### 2. Make a new video from a live event (about 6 minutes)

1. On the front page, open the **Events** tab. Its list is called **The news right now**.
2. Click a row that says **No video yet · Make the video**.
3. A dialog asks **Make a video of this story?** and says how many of today's videos are left. Click
   **Make the video**. Nothing costs money until this click, and **Not now** cancels.
4. Click **Watch it being made**.

**Expected:** the progress page counts up from **Step 1 of 8** to **Step 8 of 8**: Finding the two sides,
Searching the news, Dropping other stories, Picking a fair set, Reading the articles, Checking every claim,
Writing the script, and Recording and drawing. Counters show the model calls, the news searches and the time
so far. After 4 to 6 minutes the page says **Done / It's up.**, and the new video is at the top of **Hot**.

Some runs end with **Stopped / No video this time.** and a reason, for example that the claims didn't hold up
against the articles. The guardrail stopped that run on purpose, and nothing crashed. If the dialog says today's
videos are used up, tasks 1 and 3 still work.

### 3. Replay how a video was made, and see how each step was tuned (about 3 minutes)

1. Open any video's receipts and click **How it was made**.
2. The page opens at the end of that video's real run. It says **Done** and shows how long the run took, how
   many model calls it made and what it cost. Click **Replay the run**.
3. Go back to the site's first page and click **How it was tuned** in the top bar.

**Expected:** the replay plays the 8 steps at 10× speed, with each step's status and the calls in the order they
happened. **How it was tuned** has a section for each model step. A section explains what the step's score
means and lists each round of changes with the score and cost before and after. It also charts score against
cost and says why tuning stopped there.

## Class concepts and where they live

| Concept | Group | Where in the code | What it does here |
|---|---|---|---|
| Guardrails | Tools and Harnesses | `stringer/gate/rules.py` `failures()`, `stringer/gate/policy.py` `judge()`, `stringer/gate/core.py` `Gate.start()`, `Ticket.charge()`, `Ticket.checkpoint()`; `stringer/fact_check.py` `apply()` | Plain rules decide which events can become videos at all. A model turns away stories centered on a hurt child, and a keyword rule takes over if that model fails. The Gate enforces the limits, checks a cost estimate before any money goes out and again after the searches, and stops a run that would pass $5. After the fact check, claims the articles don't support are dropped from the story. |
| Human-in-the-loop approval | Tools and Harnesses | `web/static/feed/js/front.js` `confirmHTML()`, `confirm()`; `web/server.py` `Site.make()`; `web/static/feed/admin.html` | A run starts only after a person clicks **Make the video** in the confirm dialog. If a viewer reports a video, it stays hidden until the admin desk keeps it up, takes it down or remakes it. |
| Structured output | Tools and Harnesses | the `json_schema` in each step, e.g. `stringer/lens.py`, `stringer/brief_read.py`, `stringer/brief_merge.py`, `stringer/fact_check.py`, `stringer/script_writer.py`; `stringer/models.py` | Every model answer must fit a strict JSON schema, and calls through OpenRouter only go to hosts that support it. A bad answer gets one retry. After that the step falls back to a code rule or fails cleanly. |
| Router | Multi-Agent | `stringer/lens.py` `choose()`; `stringer/gather/plan.py` | A model decides which two sides a story has: US left and right, the two sides of a conflict abroad, or none. Its answer decides which searches run. |
| Parallel fan-out | Multi-Agent | `stringer/gather/plan.py` `run_plan()`; `stringer/brief_read.py`; `stringer/story_file.py` `build_story()` | A story's searches all run at once, and each article gets its own reading call. After the merge, the conflict check, the blindspot judge, the framing step and the early fact check run side by side. |
| Generator/critic | Multi-Agent | `stringer/script_writer.py` `write_script()`, `check_all()`, `FIX` | The writer drafts the script. Code rules and two model critics (a line check and a loaded-words check) list every problem they find. The writer rewrites the script once from that list, and the same checks run on the rewrite. |
| Running code in a sandbox | Coding Agents | `stringer/animation/__init__.py`; `stringer/animation/box.py` `refused()`, `draw()`; `render/anim/box.mjs` | For one beat of each video, a model writes JavaScript that draws a short paper-cutout animation. That code is untrusted, so it never runs in the render page. It runs in a locked box: its own headless Chrome with a throwaway profile and no network, a page that can load nothing and allows no eval, and a Web Worker with no page to reach. A watchdog stops endless loops, and only JPEG frames come out. A word check refuses code that names a way out before it runs. If anything fails, the beat keeps its normal shot. |
| Model-as-a-judge | Evaluation | `stringer/fact_check.py` `judge()`; `stringer/evals/framing_judge_eval.py`, `stringer/evals/brief_merge_eval.py`, `stringer/evals/script_eval.py` | In a live run, a model judges every claim against the articles. In the evals, judge models grade the outputs an answer key can't cover, and the framing judge is itself scored against grades a person gave by hand. |
| Offline eval suite | Evaluation | `stringer/evals/runner.py`, `stringer/evals/steps.py`, `scripts/run_eval.py`, `scripts/freeze_fixtures.py`, `tests/` | The evals run on 40 frozen test stories, so their results don't change when the web does. Each of the 13 step evals can run any model against an answer key, with cached answers and a hard cost cap. There are also about 700 offline tests on made-up data. |
| Hill-climbing | Evaluation | `web/static/atlas/tuning.html` (the site's `/tuning` page), built from the runs of `stringer/evals/runner.py` | 161 eval runs across 13 steps, each changing one thing: the model, the prompt or a code rule. The page reports every round with its score and cost. |
| Tracing and monitoring | Observability | `stringer/tracing.py` `Tracer`; `stringer/pipeline.py`; `stringer/progress.py` | Every model call is written to a local call log and sent to Langfuse. Each video is one trace, with one span per step. The same calls feed the live progress page. |

## For developers

Setup, the code layout, the commands and the deploy are in [DEVELOPERS.md](DEVELOPERS.md).

## Credits

Media bias ratings by AllSides.com (CC BY-NC 4.0). State Media Monitor 2026, MJRC (CC BY 4.0).
Domain reliability from Lin et al. 2023, PNAS Nexus. Events by Monitor the Situation.
Maps from Natural Earth (public domain) and GeoNames (CC BY 4.0). Portrait photos from Wikimedia
Commons, each credited on the video's sources card. Fonts: Inter and Source Serif 4 (SIL OFL,
licenses in `render/public/fonts/`).
