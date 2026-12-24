import { ChevronLeft, ChevronRight, type LucideIcon, MessageCircle, X } from "lucide-react";
import type { KeyboardEvent, MouseEvent } from "react";

import { useStrip } from "@/hooks/useStrip";
import {
  ASK,
  CLOSE,
  fromRecord,
  MEDIA_LABEL,
  NEXT,
  position,
  PREVIOUS,
} from "@/lib/copy";
import type { MediaItem } from "@/types/media";

import MediaSlide from "./MediaSlide";

type ButtonPress = MouseEvent<HTMLButtonElement>;

/** How far a key moves through the items. */
const STEPS: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1 };

interface MediaViewerProps {
  items: MediaItem[];
  /** Which one it opens on. */
  start: number;
  /** After it has closed, however that happened. */
  onClosed: () => void;
  /** Takes the question of the item showing. Without it, none is offered. */
  onAsk?: (question: string) => void;
}

/**
 * One item at a time, over the whole window.
 *
 * A modal <dialog>, which the browser draws above the page whatever the chat
 * sits in: embedded in a narrow box on somebody else's site it still gets the
 * full screen. Keeping the focus inside, closing on Escape and handing the
 * focus back to the row that opened it come with the element.
 */
export default function MediaViewer({ items, start, onClosed, onAsk }: MediaViewerProps) {
  const { ref: strip, index, onScroll, goTo } = useStrip(start, items.length);
  const item = items[index];

  if (!item) {
    return null;
  }

  return (
    <dialog
      ref={openAsModal}
      className="media-viewer"
      aria-label={MEDIA_LABEL}
      onClose={onClosed}
      onKeyDown={stepByKey.bind(null, goTo, index)}
      onKeyDownCapture={keepEscapeFromHost}
    >
      <div className="media-bar chat-ui">
        <span className="media-position" aria-live="polite">
          {position(index + 1, items.length)}
        </span>
        <IconButton label={CLOSE} icon={X} onPress={closeViewer} />
      </div>

      <div ref={strip} className="media-strip" onScroll={onScroll}>
        {items.map(slideFor.bind(null, index, start))}
      </div>

      <div className="media-caption">
        <p className="media-title">{item.title}</p>
        <p>{item.description}</p>
        <p className="media-record">{fromRecord(item.record)}</p>
      </div>

      <div className="media-bar chat-ui">
        <IconButton
          label={PREVIOUS}
          icon={ChevronLeft}
          atEnd={index === 0}
          onPress={goTo.bind(null, index - 1)}
        />
        {onAsk && item.question && <AskButton question={item.question} onAsk={onAsk} />}
        <IconButton
          label={NEXT}
          icon={ChevronRight}
          atEnd={index === items.length - 1}
          onPress={goTo.bind(null, index + 1)}
        />
      </div>
    </dialog>
  );
}

interface IconButtonProps {
  label: string;
  icon: LucideIcon;
  /**
   * Nothing further this way. Said, not enforced with `disabled`: the button
   * just pressed would lose the focus, and the arrow keys would stop with it.
   */
  atEnd?: boolean;
  onPress: (event: ButtonPress) => void;
}

function IconButton({ label, icon: Icon, atEnd, onPress }: IconButtonProps) {
  return (
    <button
      type="button"
      className="media-button"
      aria-label={label}
      aria-disabled={atEnd}
      onClick={onPress}
    >
      <Icon size={22} aria-hidden="true" />
    </button>
  );
}

/**
 * The slide for one item. Only the one showing can be reached, and only the
 * one pressed to get here plays by itself.
 */
function slideFor(index: number, start: number, item: MediaItem, place: number) {
  return <MediaSlide key={item.id} item={item} showing={place === index} opened={place === start} />;
}

interface AskButtonProps {
  question: string;
  onAsk: (question: string) => void;
}

/**
 * The question itself, as the button's words, so the visitor sees what will
 * be asked before pressing. It goes in the composer, unsent: questions are
 * counted, and the visitor may want to change it.
 */
function AskButton({ question, onAsk }: AskButtonProps) {
  return (
    <button type="button" className="media-ask" onClick={askAndClose.bind(null, question, onAsk)}>
      <MessageCircle size={16} aria-hidden="true" />
      <span className="visually-hidden">{ASK}</span>
      {question}
    </button>
  );
}

/** Closes first: the composer the question goes in is underneath. */
function askAndClose(question: string, onAsk: (question: string) => void, event: ButtonPress) {
  closeViewer(event);
  onAsk(question);
}

/** Given to the dialog as its ref, so it opens as soon as it is on the page. */
function openAsModal(dialog: HTMLDialogElement | null) {
  if (dialog && !dialog.open) {
    dialog.showModal();
  }
}

function closeViewer(event: ButtonPress) {
  event.currentTarget.closest("dialog")?.close();
}

function stepByKey(goTo: (next: number) => void, index: number, event: KeyboardEvent) {
  goTo(index + stepFor(event));
}

/** Which way a key moves. None on a video, where the arrows wind it. */
function stepFor(event: KeyboardEvent): number {
  if (event.target instanceof HTMLVideoElement) {
    return 0;
  }

  return STEPS[event.key] ?? 0;
}

/**
 * Escape closes this and nothing else. The key would go on to the host's page,
 * where the chat may sit in a dialog whose own handler closes that as well.
 */
function keepEscapeFromHost(event: KeyboardEvent) {
  if (event.key === "Escape") {
    event.stopPropagation();
  }
}
