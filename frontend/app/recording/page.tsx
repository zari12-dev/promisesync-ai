"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { useAsync } from "@/lib/hooks";
import { day } from "@/lib/format";
import { Empty, ErrorNote, Loading, SectionTitle, Tag } from "@/components/Bits";
import type { WatcherSetUp } from "@/lib/types";

/**
 * Setting up a computer to send its recordings in, once, and then never again.
 *
 * Why this page exists at all: the words spoken in a meeting only reach us
 * from the machine that was in the meeting. On a plan without cloud
 * transcripts there is nowhere else they exist. Something therefore has to
 * run on that machine — but it should run the way a backup client runs,
 * which is to say invisibly, after one visit to one page.
 *
 * The credential is shown once and never again, because only its hash is
 * kept. That is deliberate and worth the inconvenience: a credential the
 * application could read back out is a credential anyone who reached the
 * application could read.
 */
export default function RecordingPage() {
  const watchers = useAsync(() => api.watchers(), []);
  const [label, setLabel] = useState("");
  const [made, setMade] = useState<WatcherSetUp | null>(null);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  async function setUp() {
    setBusy(true);
    setProblem("");
    try {
      setMade(await api.setUpWatcher(label));
      setLabel("");
      watchers.reload();
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "Could not set that up.");
    } finally {
      setBusy(false);
    }
  }

  async function stop(id: number) {
    try {
      await api.stopWatcher(id);
      watchers.reload();
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "Could not switch that off.");
    }
  }

  const live = (watchers.data ?? []).filter((w) => !w.revoked_at);

  return (
    <main className="mx-auto w-full max-w-3xl px-5 py-8">
      <header className="mb-6">
        <h1 className="m-0 text-2xl">Recording</h1>
        <p className="m-0 mt-1 text-[15px] text-mute">
          What is said in a meeting only exists on the computer that was in the meeting.
          Set that computer up once here, and every call it records afterwards is
          transcribed and checked on its own.
        </p>
      </header>

      {problem ? <ErrorNote message={problem} /> : null}

      {made ? <SetUpSteps made={made} onDone={() => setMade(null)} /> : null}

      {!made ? (
        <section className="mb-7 rounded-lg border border-rule bg-raised p-5">
          <SectionTitle>Set up a computer</SectionTitle>
          <p className="m-0 mb-3 text-sm text-mute">
            Do this on the computer that hosts the meetings. It takes one command, once.
          </p>
          <div className="flex flex-wrap gap-2">
            <input
              value={label}
              onChange={(event) => setLabel(event.target.value)}
              placeholder="Which computer is this? e.g. Reception laptop"
              maxLength={100}
              className="min-w-[260px] flex-1 rounded border border-rule bg-bg px-3 py-2 text-sm"
            />
            <button
              type="button"
              onClick={setUp}
              disabled={busy}
              className="rounded bg-accent px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
            >
              {busy ? "Setting up…" : "Set up"}
            </button>
          </div>
        </section>
      ) : null}

      <SectionTitle>Computers sending recordings in</SectionTitle>
      {watchers.loading ? <Loading what="Loading computers" /> : null}
      {watchers.error ? (
        <ErrorNote message={watchers.error} onRetry={watchers.reload} />
      ) : null}
      {!watchers.loading && !watchers.error && live.length === 0 ? (
        <Empty
          title="No computer is set up yet"
          hint="Until one is, meeting recordings have to be uploaded by hand."
        />
      ) : null}

      <ul className="m-0 list-none p-0">
        {live.map((watcher) => (
          <li
            key={watcher.id}
            className="mb-2 flex items-center justify-between rounded-lg border border-rule bg-raised px-4 py-3"
          >
            <div>
              <div className="text-sm font-medium">{watcher.label}</div>
              <div className="mt-0.5 text-xs text-mute">
                {watcher.last_used_at ? (
                  <>Last sent a recording {day(watcher.last_used_at)}</>
                ) : (
                  /* Never having sent anything is how an unfinished set-up
                     looks, and it is indistinguishable from a quiet month of
                     meetings unless we say so. */
                  <Tag tone="amber">Has not sent anything yet</Tag>
                )}
              </div>
            </div>
            <button
              type="button"
              onClick={() => stop(watcher.id)}
              className="rounded border border-rule px-3 py-1.5 text-xs text-mute hover:text-ink"
            >
              Switch off
            </button>
          </li>
        ))}
      </ul>
    </main>
  );
}

/** The one-time instructions, including the credential that is shown once. */
function SetUpSteps({ made, onDone }: { made: WatcherSetUp; onDone: () => void }) {
  const [copied, setCopied] = useState("");
  const command = `.venv\\Scripts\\python.exe scripts\\install_watcher.py --token ${made.token} --api ${
    typeof window === "undefined" ? "" : window.location.origin.replace(":3000", ":8001")
  } --buyer "${made.buyer}"`;

  function copy(what: string, text: string) {
    navigator.clipboard.writeText(text);
    setCopied(what);
  }

  return (
    <section className="mb-7 rounded-lg border border-accent bg-raised p-5">
      <SectionTitle>Set up “{made.watcher.label}”</SectionTitle>

      <p className="m-0 mb-4 text-sm text-mute">
        Run this on that computer. It installs the watcher to start with Windows and
        then stay out of the way — you will not see it again.
      </p>

      <pre className="m-0 mb-2 overflow-x-auto rounded border border-rule bg-bg p-3 text-xs">
        {command}
      </pre>
      <button
        type="button"
        onClick={() => copy("command", command)}
        className="mb-5 rounded border border-rule px-3 py-1.5 text-xs"
      >
        {copied === "command" ? "Copied" : "Copy command"}
      </button>

      <div className="mb-4 rounded border border-amber/40 bg-amber/5 p-3 text-sm">
        <strong className="block">Copy it now.</strong>
        The code in it is shown this once and is not stored anywhere it can be read
        back. If you lose it, set the computer up again — nothing breaks, you just get
        a new one.
      </div>

      <div className="text-sm">
        <strong className="block mb-1">Two settings in Zoom, on that computer</strong>
        <ol className="m-0 pl-5 text-mute">
          <li>Settings → Recording → record to this computer.</li>
          <li>
            Settings → Recording → <em>Record a separate audio file for each
            participant</em>. Without this there is no way to tell who said what, and a
            promise needs both a supplier who offered and a buyer who accepted.
          </li>
        </ol>
      </div>

      <button
        type="button"
        onClick={onDone}
        className="mt-5 rounded bg-accent px-4 py-2 text-sm font-medium text-white"
      >
        Done
      </button>
    </section>
  );
}
