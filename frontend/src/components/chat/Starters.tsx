import { ArrowUp } from "lucide-react";

import { STARTERS_LABEL, starterQuestions } from "@/lib/copy";
import { possessive } from "@/lib/pronouns";

import { useControls } from "./ChatProvider";

/**
 * Questions to start with, under the greeting, for someone who does not know
 * what to ask. A press sends one: every word of it is on the button, so there
 * is nothing left to read first.
 *
 * Always here, and shown or hidden by CSS from what is on the page
 * (`.starters` in styles/chat.css). Hidden, they are no stop for a keyboard.
 */
export default function Starters() {
  const { owner, sendMessage } = useControls();

  return (
    <ul className="starters" aria-label={STARTERS_LABEL}>
      {starterQuestions(owner.name, possessive(owner.pronouns)).map((question) => (
        <li key={question}>
          <Starter question={question} onAsk={sendMessage} />
        </li>
      ))}
    </ul>
  );
}

interface StarterProps {
  question: string;
  onAsk: (question: string) => void;
}

function Starter({ question, onAsk }: StarterProps) {
  return (
    <button
      type="button"
      className="button button-wide button-starter"
      // A part (EMBED.md), for a host to shape. Its colours are variables.
      part="starter"
      // Keeps the focus where it is, as the send button does (Input.tsx): on a
      // phone the keyboard would close and move this from under the finger.
      onMouseDown={(event) => event.preventDefault()}
      onClick={() => onAsk(question)}
    >
      <span>{question}</span>
      <ArrowUp aria-hidden="true" />
    </button>
  );
}
