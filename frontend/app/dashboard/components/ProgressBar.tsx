const ProgressBar = ({ label, percent }: { label: string; percent: number }) => (
  <div
    role="progressbar"
    aria-label={label}
    aria-valuemin={0}
    aria-valuemax={100}
    aria-valuenow={percent}
    className="h-1.5 w-full overflow-hidden rounded-full bg-slate-200"
  >
    <div
      className="h-full rounded-full bg-amber-500 transition-[width]"
      style={{ width: `${percent}%` }}
    />
  </div>
);

export default ProgressBar;
