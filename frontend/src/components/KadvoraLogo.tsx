interface KadvoraLogoProps {
  className?: string;
}

/**
 * Official Kadvora brand mark ("Sello en Espacio Negativo · La Forja")
 * Exact master paths from docs/assets/kadvora-mark-{dark,light}.svg,
 * automatically adapting body (#F5F3EF / #18181B) and forged wedge (#D97706 / #B45309) to theme.
 */
export function KadvoraLogo({ className = "h-8 w-8" }: KadvoraLogoProps) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 128 128"
      fill="none"
      aria-hidden="true"
      className={`${className} shrink-0`}
    >
      <path
        d="M34 16H90L52 54V32H37V96H52V74L90 112H34L16 94V34L34 16Z"
        fill="var(--kadvora-mark-body)"
      />
      <path
        d="M103 25L112 34V94L103 103L64 64L103 25Z"
        fill="var(--kadvora-mark-wedge)"
      />
    </svg>
  );
}
