/**
 * The project intake's card (docs/specs/app.md, rule 25): Data Director's greeting and the next
 * question, at the top of the conversation, before the researcher has typed anything. The
 * questions are the harness's (`dd_sdk.intake`), read from the server with their current answers;
 * the card asks them one at a time, each drawn as a reply's choice question is (`QuestionField`).
 *
 * Next records the answer and moves on; Skip passes one question by for this visit only, so it is
 * asked again next time; **Skip these questions** dismisses the intake. Once nothing is left to
 * ask, the card says which phase the project starts at and which step is suggested first, both
 * from the progress the server answered with, named from the server's process flow. Where the
 * suggestion passed over earlier steps of its phase that no agent here serves (`passed_over`), the
 * card names them and says why, so that a suggestion out of the process's order is explained.
 *
 * Asked again from the phase tracker, the card walks every question with its current answer
 * chosen, and records only what changed. Each new question, and the summary, is announced in the
 * page's polite live region, unless the card is hidden behind another way of replying; the focus
 * moves to it only once the researcher has acted. The card takes the message box's place
 * (`ReplyArea`), but is not a turn and never holds up the box: "Reply in my own words instead"
 * shows it. Where the page offers it, **Attach a file** leads the question's actions and keeps a
 * document to the project at once (`attach`), as the project's Documents page does.
 *
 * An entry point Data Director worked out from what the researcher said answers the entry
 * question, but only as Data Director's: the card asks it with that answer chosen and says whose
 * it is, and Next records it as the researcher's own. Skipping it records nothing.
 *
 * An answer may carry a notice, which the card shows as soon as it is chosen and keeps showing
 * once it is recorded (`notices` on the question); it changes no step.
 */

import "./ChoiceQuestion.css";
import "./QuestionSeries.css";
import "./IntakeCard.css";

import { ArrowRight, Check, SkipForward, X } from "lucide-react";
import { type FormEvent, type ReactNode, type Ref, useEffect, useId, useImperativeHandle, useRef, useState } from "react";

import type { ProcessFlow } from "../../flow/types";
import type { IntakeQuestion, ProjectIntake } from "../../project/api";
import { errorMessage } from "../../run/api";
import { Button } from "../ui/Button";
import { type Draft, QuestionField, answerOf } from "./ChoiceQuestion";
import type { QuestionFocus } from "./QuestionSeries";

interface Summary {
  phase: string | null;
  step: string | null;
  /** Why the suggestion is not the phase's first step, or null when it is. */
  passedOver: string | null;
}

/** The phase a project at `entry` starts at and the step suggested first, by their names, with
 * why any earlier step of that phase was passed over. */
function summaryOf(flow: ProcessFlow | null, intake: ProjectIntake): Summary {
  const { entry, suggested, passed_over } = intake.progress;
  const startsAt = flow?.entries.find((e) => e.number === entry)?.starts_at;
  const phase = flow?.phases.find((p) => p.number === startsAt) ?? null;
  const steps = flow?.phases.flatMap((p) => p.steps) ?? [];
  const step = steps.find((s) => s.id === suggested) ?? null;
  const passed = passed_over.flatMap((id) => steps.find((s) => s.id === id)?.label ?? []);
  return {
    phase: phase ? `Phase ${phase.number}, ${phase.name}` : null,
    step: step ? step.label : null,
    passedOver: step && passed.length > 0 ? passedOverText(passed) : null,
  };
}

/** Why the steps named were passed over for the one suggested (#1377). */
function passedOverText(labels: readonly string[]): string {
  const named = labels.map((l) => `“${l}”`).join(labels.length > 2 ? ", " : " and ");
  const one = labels.length === 1;
  const it = one ? "it" : "them";
  return (
    `${named} ${one ? "comes" : "come"} first in the process, but Data Director cannot help ` +
    `with ${it} yet, so this is the first step it can guide you through. You can still work ` +
    `on ${it} yourself at any time.`
  );
}

/** What the answers chosen say at once: the notices of the answers recorded, and of the one
 * selected for the question shown, each once and in the order of the questions. */
function noticesOf(
  intake: ProjectIntake,
  shown: IntakeQuestion | undefined,
  chosen: readonly string[],
): string[] {
  const notices = intake.questions.flatMap((q) => {
    const values = q.question_id === shown?.question_id ? chosen : (q.answer_values ?? []);
    return values.map((v) => q.notices?.[v]).filter((n): n is string => Boolean(n));
  });
  return [...new Set(notices)];
}

/** The intake's entry question, whose answer is the project's entry point (`dd_sdk.intake.ENTRY`). */
const ENTRY_QUESTION = "intake.entry";

function sameValues(a: readonly string[], b: readonly string[] | null): boolean {
  return b !== null && a.length === b.length && a.every((v) => b.includes(v));
}

export function IntakeCard({
  intake,
  again = false,
  flow,
  onAnswer,
  onDismiss,
  onClose,
  onStart,
  onAnnounce,
  attach,
  hidden,
  ref,
}: {
  intake: ProjectIntake;
  /** Asked again from the phase tracker: every question, with its current answer chosen. */
  again?: boolean;
  flow: ProcessFlow | null;
  /** Records an answer; resolves with the intake anew, or rejects saying why it was refused. */
  onAnswer: (questionId: string, values: string[]) => Promise<ProjectIntake>;
  /** Records the intake dismissed. */
  onDismiss: () => void;
  /** Closes the card, recording nothing. */
  onClose: () => void;
  /** Starts the conversation with the suggested step, sending the message given as the
   * researcher's opening turn; absent once the project's conversation has begun. */
  onStart?: ((message: string) => void) | undefined;
  onAnnounce: (text: string) => void;
  /** What attaches a file to the project, led in the question's actions. */
  attach?: ReactNode;
  /** Hidden behind another way of replying, so what it shows is not announced. */
  hidden?: boolean;
  ref?: Ref<QuestionFocus>;
}) {
  const id = useId();
  // The questions passed by in this visit: skipped, or, asked again, answered.
  const [passed, setPassed] = useState<ReadonlySet<string>>(new Set());
  const [drafts, setDrafts] = useState<Record<string, Draft>>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const legend = useRef<HTMLLegendElement>(null);
  const ending = useRef<HTMLHeadingElement>(null);
  // The focus moves only once the researcher has acted, never when the card first shows.
  const moved = useRef(false);

  // An entry point Data Director recorded is offered for the researcher to confirm.
  const byModel = (q: IntakeQuestion): boolean =>
    q.question_id === ENTRY_QUESTION &&
    q.answer_values !== null &&
    intake.progress.entry_source === "model";
  const shown: IntakeQuestion | undefined = intake.questions.find(
    (q) => !passed.has(q.question_id) && (again || q.answer_values === null || byModel(q)),
  );
  // A suggestion Data Director read in what the researcher wrote is offered chosen (#908).
  const draftOf = (q: IntakeQuestion): Draft =>
    drafts[q.question_id] ?? { values: q.answer_values ?? q.suggested_values ?? [], words: "" };
  const taken = shown ? takenNote(shown, byModel(shown)) : null;
  const notices = noticesOf(intake, shown, shown ? draftOf(shown).values : []);
  const complete = intake.state === "complete";
  const summary = summaryOf(flow, intake);
  // The step the researcher may start the conversation with, once the intake is complete.
  const startWith = complete && onStart ? summary.step : null;
  const said = shown
    ? shown.question.question_prompt
    : complete
      ? [
          summary.phase && `Your project starts at ${summary.phase}.`,
          summary.step && `Suggested first step: ${summary.step}.`,
          summary.passedOver,
        ]
          .filter(Boolean)
          .join(" ") || "Thank you: your answers are recorded."
      : "You can answer the setup questions later from the phase tracker.";

  useImperativeHandle(ref, () => ({ focus: () => (legend.current ?? ending.current)?.focus() }));

  useEffect(() => {
    if (!hidden) onAnnounce(moved.current || !shown ? said : `Data Director asks: ${said}`);
    if (moved.current) (shown ? legend.current : ending.current)?.focus();
    // Announced when what the card shows changes, not when the callback does.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shown?.question_id, said]);

  function pass(questionId: string) {
    moved.current = true;
    setError(null);
    setPassed((was) => new Set([...was, questionId]));
  }

  async function next(event: FormEvent) {
    event.preventDefault();
    if (!shown || busy) return;
    const answer = answerOf(shown.question, draftOf(shown));
    if (!answer) {
      setError("Choose an answer, or skip the question.");
      return;
    }
    if (again && !byModel(shown) && sameValues(answer.answer_values, shown.answer_values)) {
      pass(shown.question_id);
      return;
    }
    setBusy(true);
    try {
      await onAnswer(shown.question_id, answer.answer_values);
      // Asked again, the answered question is passed by; else the server's answer moves on.
      if (again) pass(shown.question_id);
      else {
        moved.current = true;
        setError(null);
      }
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="choice-question intake-card" aria-labelledby={`${id}-heading`}>
      <h3 id={`${id}-heading`} className="intake-card-heading">
        {again ? "Setup questions" : "Data Director"}
      </h3>
      {!again && (
        <p>
          Before you start, a few questions place your project in the process. Answer, skip them,
          or reply in your own words at any time.
        </p>
      )}
      {notices.map((notice) => (
        <p key={notice} role="note" className="intake-card-notice">
          {notice}
        </p>
      ))}
      {taken && (
        <p role="note" className="intake-card-notice">
          {taken}
        </p>
      )}
      {shown ? (
        <form onSubmit={(e) => void next(e)} aria-labelledby={`${id}-heading`}>
          <fieldset className="question-step" disabled={busy}>
            <QuestionField
              key={shown.question_id}
              question={shown.question}
              draft={draftOf(shown)}
              onChange={(draft) => {
                setDrafts((was) => ({ ...was, [shown.question_id]: draft }));
                setError(null);
              }}
              error={error}
              legendRef={legend}
            />
          </fieldset>
          <div className="question-actions">
            {attach}
            <Button
              variant="quiet"
              icon={SkipForward}
              onPress={() => pass(shown.question_id)}
              isDisabled={busy}
            >
              Skip
            </Button>
            <Button type="submit" variant="primary" icon={ArrowRight} isPending={busy}>
              Next
            </Button>
            <Button variant="quiet" icon={X} onPress={again ? onClose : onDismiss} isDisabled={busy}>
              Skip these questions
            </Button>
          </div>
        </form>
      ) : (
        <IntakeEnding
          ref={ending}
          complete={complete}
          summary={summary}
          startWith={startWith}
          onStart={onStart}
          onClose={onClose}
        />
      )}
    </section>
  );
}

/** How the card ends once nothing is left to ask: where the project starts and the step suggested
 * first, with the offer to start there; or, the questions skipped, where to answer them later. */
function IntakeEnding({
  complete,
  summary,
  startWith,
  onStart,
  onClose,
  ref,
}: {
  complete: boolean;
  summary: Summary;
  /** The step the researcher may start the conversation with, if they may. */
  startWith: string | null;
  onStart?: ((message: string) => void) | undefined;
  onClose: () => void;
  ref: Ref<HTMLHeadingElement>;
}) {
  return (
    <div className="intake-card-ending">
      <h4 ref={ref} tabIndex={-1}>
        {complete ? "Where your project starts" : "Questions skipped"}
      </h4>
      {complete ? (
        <>
          {summary.phase && (
            <p>
              Your project starts at <strong>{summary.phase}</strong>.
            </p>
          )}
          {summary.step && (
            <p>
              Suggested first step: <strong>{summary.step}</strong>.
            </p>
          )}
          {summary.passedOver && <p>{summary.passedOver}</p>}
          {!summary.phase && !summary.step && <p>Thank you: your answers are recorded.</p>}
          {startWith && (
            <p>Data Director can guide you through it now, or you can ask your own question.</p>
          )}
        </>
      ) : (
        <p>You can answer the setup questions later from the phase tracker.</p>
      )}
      {startWith && onStart ? (
        <div className="question-actions">
          <Button
            variant="primary"
            icon={ArrowRight}
            onPress={() =>
              onStart(`I've answered the setup questions. Let's start with: ${startWith}.`)
            }
          >
            Start with {startWith}
          </Button>
          <Button icon={X} onPress={onClose}>
            Not now
          </Button>
        </div>
      ) : (
        <Button icon={Check} onPress={onClose}>
          Close
        </Button>
      )}
    </div>
  );
}

/** What the card says when the answer chosen for `q` is Data Director's, not the researcher's:
 * an entry point it recorded (`byModel`), or an answer it read in what they wrote (#908), each
 * for them to confirm; null when the answer is theirs or there is none. */
function takenNote(q: IntakeQuestion, byModel: boolean): string | null {
  if (byModel) {
    return "Worked out by Data Director from what you said. Choose Next to confirm, or pick another.";
  }
  if (q.answer_values === null && q.suggested_values?.length) {
    return "Taken by Data Director from what you wrote. Choose Next to confirm, or pick another.";
  }
  return null;
}
