export function PrimaryButton({
  children,
  type = "button",
  className = "",
  disabled = false,
  ...rest
}) {
  return (
    <button
      type={type}
      disabled={disabled}
      className={`btn btn-kb-primary ${className}`.trim()}
      {...rest}
    >
      {children}
    </button>
  );
}

export function SecondaryButton({
  children,
  type = "button",
  className = "",
  disabled = false,
  ...rest
}) {
  return (
    <button
      type={type}
      disabled={disabled}
      className={`btn btn-kb-secondary ${className}`.trim()}
      {...rest}
    >
      {children}
    </button>
  );
}
