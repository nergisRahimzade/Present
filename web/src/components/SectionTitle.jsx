/** Section header: a handwritten title that names the section, and one plain line on what it does. */
export function SectionTitle({ title, sub }) {
  return (
    <div>
      <h2 className="font-hand text-3xl leading-none font-semibold">{title}</h2>
      {sub && <p className="mt-1 text-sm text-roast">{sub}</p>}
    </div>
  )
}
