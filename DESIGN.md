## 1. User story

As a person who gets their news primarily from social media, I want a short-form content platform that lets me stay up to date with world news and get an overview of both narratives on contested issues instead of one that supplies quick dopamine spikes and distractions. That way, I can consider more facts and perspectives to develop my own opinion.

## 2. Design

Stringer is an agentic short-form content site that intakes worldwide news from [Monitor the Situation](https://monitor-the-situation.com). A user can click on any event and have the platform create a video of about 60 seconds in length that explains the event through animation and a narrator, highlighting what different news outlets focus on and omit when relaying the story. All created videos live in the feed and are available to watch at any time.

The video generation runs a pre-determined chain of steps, calling subagents step-by-step and checking their outputs programmatically and via LLM judges, and works as follows:

Every time someone visits the site, and the pulled event list is older than 5 minutes, the website uses the MTS API to pull current events. Eligible events (Severity 2+, 7+ reports) pass through an LLM filter gate, which declines stories involving children under 13 being the main victim of a situation (policy choice). Events let through appear on the event list, with their headlines. 

Video job works as below:
![Video job flow](docs/design/diagram-1.png)

From there, a story file is assembled:
![Story file flow](docs/design/diagram-2.png)

Then, a fact-checking layer:
1. Code checks whether each quote from a Claim is really found in the article.
2. For valid claims, an LLM judges if the quotes actually back the claim.
3. Confirmed facts stay in the checked story file, unconfirmed are removed, on-the-verge are noted to be stated along with their source

Then, the script is written, by creating a series of beats ("scenes" with their claims, contents and text to be narrated):

![Script flow](docs/design/diagram-3.png)

Finally, the video is assembled:

![Video assembly flow](docs/design/diagram-4.png)

## 3. Evaluation

To ensure Stringer holds up with the user story, I used a hill-climbing approach that entailed comparing different models as the first step, then prompt-tuning until the results were satisfactory. All this was done on a pre-made set of evals with frozen inputs for fair comparison. A full write-up of the process is available at https://stringer-web-gbekzxdiya-ue.a.run.app/tuning


### Lens (side picker):
Evaluated on correct side split out of 40 stories.
Stringer has ready-made side lists, saved lists of the outlets in each camp (Russian against Ukrainian media, for example). It was, however, evaluated without access to those, the model had to build the sides itself from the outlet table.

Baseline: Plain-code rule. 16/40
Tested 5 models, then tuned the prompt for Haiku to land on 36/40, at 0.06 cents per story.

### Facts:
I looked through extracted facts from the MTS summaries, and labeled which of those are must-have for each story. This was the answer key: % coverage of the must have facts, with coverage being the number of facts ending up as claims in the story file, scored by LLM-as-a-judge.
I tested single- and multi-step approaches, from one model reading all 10 articles and creating the entire story file, to a process of first extracting fact cards with quotes, then merging them into claims.
The baseline was a one-call solution, 77% coverage with DeepSeek.
Settled solution was found after 9 rounds of tailoring. 88% coverage.

### Blindspots
Blindspots were defined as facts one side tells, but the other doesn't. They are proposed via code as claims with 2 or more independent sources on one side, where the other side with at least 2 articles doesn't mention them. Then, DeepSeek reads the latter side's articles and judges if they really are omitted.
Through 5 prompt tuning rounds, the best one found 45 blindspots in 26 stories, 38 being right (84%). The tuning rounds were "hand-checked" by Opus 5.5.

### Video Length
First video target length was 60 seconds max, but upon iteration I loosened the limit to 72s. Script writer is still told to aim for 135-165 words, with hard code-enforced limits of 115-180.
Time is measured by TTS audio file length + 1.5s sources card at the end. Overly long videos are sped up by up to 12% programmatically, retaining the pitch. Results were checked and approved organoleptically.

## 4. Token cost

![Token cost per video](docs/design/diagram-5.png)

Averages over 9 made videos. Google Cloud Run cost not counted. ElevenLabs: $6 per 30,000 credits (free currently because am on student plan). Evals cost $20.24 over 161 runs

## 5. Metrics

Already being tracked:
- Langfuse trace per video, with tokens per step, inputs/outputs, cost
- daily total spend, per-video spend
- viewer reports

In the case of scaling, what I would track:
- Watches per video, video watchthrough rate; to find where people lose interest and iterate on the animation part
- Narrative balance; how often one of the sides comes up empty to iterate on improving the side-balancing step
- Cost per view; a video is made once, but can be watched multiple times. At 30+ views per video, I'd already be at below 1 cent per view. 
- GCP usage cost

I'd consider adding advertisements as a source of revenue. 

## 6. Risks

I was most unsure of how to make the video-generation work. Initial thought was to have a powerful model write animation code, but decided the cost/time wasn't viable. First approach involved solely using a predetermined set of beat templates. To spice it up, I decided to try cheap-model-written short scene animation to put into the video. Custom animation drew in 8 of 9 live videos, about 4.4¢ each. Falls back to default beat if it fails.

Another issue for me was picking must-have facts. I have no media/journalism training. I decided on an eval metric that doesn't penalize adding extra side facts, but only focuses on the ones I deemed to be important on test stories.

## 7. Concept map

![Class concepts](docs/design/diagram-6.png)
