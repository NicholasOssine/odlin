export function Suggestions({ names, onSelect }: { names: string[]; onSelect: (name: string) => void }) {
  if (!names.length) return null;
  return (
    <div className="suggestions">
      <span>Did you mean</span>
      {names.map((name) => (
        <button key={name} type="button" onClick={() => onSelect(name)}>{name}</button>
      ))}
    </div>
  );
}
