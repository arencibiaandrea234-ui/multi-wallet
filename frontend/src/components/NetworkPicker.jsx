import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";

export const NetworkPicker = ({ type, value, onChange, max, allowedIds, testPrefix = "network" }) => {
  const { data = [] } = useQuery({ queryKey: ["networks"], queryFn: api.networks });
  const list = data.filter((n) => (!type || n.type === type) && (!allowedIds || allowedIds.includes(n.id)));

  const toggle = (id) => {
    if (value.includes(id)) onChange(value.filter((x) => x !== id));
    else if (!max || value.length < max) onChange([...value, id]);
  };

  return (
    <div className="flex flex-wrap gap-2" data-testid={`${testPrefix}-picker`}>
      {list.map((n) => {
        const on = value.includes(n.id);
        return (
          <button
            key={n.id}
            type="button"
            onClick={() => toggle(n.id)}
            data-testid={`${testPrefix}-chip-${n.id}`}
            aria-pressed={on}
            className={`rounded-full border px-3 py-1.5 text-xs transition-colors duration-200 ${
              on
                ? "border-primary bg-primary text-primary-foreground"
                : "border-border text-muted-foreground hover:border-primary/60 hover:text-foreground"
            }`}
          >
            {n.name}
          </button>
        );
      })}
    </div>
  );
};
