import { Message } from "@/types/chat";

import Markdown from "./Markdown";
import Progress from "./Progress";

interface MessageBubbleProps {
  message: Message;
}

export default function MessageBubble({
  message,
}: MessageBubbleProps) {
  const isUser = message.role === "user";

  return (
    <div
      className={`message ${isUser ? "message-user" : "message-bot"}`}
    >
      {/* Parts (EMBED.md): every message is a `bubble`, and a
          `user-bubble` or a `bot-bubble` too, so a host can style them
          together or apart — raise the questions, set the replies as plain
          text — with CSS of its own. */}
      <div
        className="message-bubble chat-message"
        part={`bubble ${isUser ? "user-bubble" : "bot-bubble"}`}
      >
        <BubbleContent message={message} />
      </div>
    </div>
  );
}

/**
 * What the bubble holds: the step a reply is waiting on, the typing dots
 * when there is no step to name, or the text once the first word arrives.
 */
function BubbleContent({ message }: MessageBubbleProps) {
  const isTyping =
    message.status === "streaming" && message.content === "";

  if (isTyping && message.progress) {
    return <Progress progress={message.progress} />;
  }

  if (isTyping) {
    return (
      <div
        className="typing-dots"
        aria-label="Generating a reply"
      >
        <span className="chat-typing-dot" />
        <span className="chat-typing-dot" />
        <span className="chat-typing-dot" />
      </div>
    );
  }

  return <Markdown>{message.content}</Markdown>;
}
