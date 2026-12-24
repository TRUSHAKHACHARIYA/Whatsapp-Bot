import next from "eslint-config-next/core-web-vitals";

const config = [
  { ignores: [".next/**", "next-env.d.ts"] },
  ...next,
  {
    // React Compiler advice, and the compiler is not used here. Pages are prerendered,
    // so the URL and saved session can only be read after mounting.
    rules: { "react-hooks/set-state-in-effect": "warn" },
  },
];

export default config;
