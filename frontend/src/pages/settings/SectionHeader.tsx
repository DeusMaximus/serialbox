/** Every settings section opens with one of these, so the h1 → h2 → Card h3
 *  heading order holds whichever section a deep link lands on. */
export function SectionHeader({ title, description }: { title: string; description: string }) {
  return (
    <div>
      <h2 className="text-lg font-semibold text-text">{title}</h2>
      <p className="mt-0.5 text-sm text-muted">{description}</p>
    </div>
  );
}
