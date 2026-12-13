/** Why the server has not taken a form. It stays at the form until the next try. */
export default function SaveError({ text }: { text?: string }) {
  if (!text) return null;
  return <p role="alert" className="text-sm text-spotify-red break-words">{text}</p>;
}
