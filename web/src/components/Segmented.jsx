// A row of radio buttons styled as one pill: "Small box / Large box".
export function Segmented({ name, value, onChange, options }) {
  return (
    <div role="radiogroup" className="well grid auto-cols-fr grid-flow-col gap-1 p-1">
      {options.map((opt) => {
        const active = opt.value === value
        return (
          <label
            key={opt.value}
            className={`cursor-pointer rounded-[0.65rem] px-2 py-2 text-center transition ${
              active ? 'bg-paper text-espresso shadow-[0_1px_0_#fff_inset,0_2px_8px_-3px_rgb(43_33_27/.35)]' : 'text-roast hover:text-espresso'
            }`}
          >
            <input
              type="radio"
              name={name}
              value={opt.value}
              checked={active}
              onChange={() => onChange(opt.value)}
              className="sr-only"
            />
            <span className="block font-ui text-[1.05rem]">{opt.label}</span>
            {opt.sub && <span className="block font-mono text-[0.6875rem] text-mocha">{opt.sub}</span>}
          </label>
        )
      })}
    </div>
  )
}
