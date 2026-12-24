/** A picture or video a CV record can show, as `GET /media` lists it. */
export interface MediaItem {
  id: string;
  kind: "image" | "video";
  /** Both addresses are relative to the API; `mediaUrl` completes them. */
  url: string;
  poster_url: string | null;
  title: string;
  description: string;
  alt: string;
  /** A video's length, when the record gives one. */
  seconds: number | null;
  /** What the viewer offers to ask about it, written with the record. */
  question: string | null;
  /** The title of the CV record it belongs to. */
  record: string;
}
