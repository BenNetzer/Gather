// Leave both empty to run in demo mode (reads data/events.json, form submissions stay in this browser).
// Fill them in after running supabase/schema.sql (Supabase → Project Settings → API).
// The anon key is public by design; never put the service_role key here.
window.GATHER_CONFIG = {
  SUPABASE_URL: "",
  SUPABASE_ANON_KEY: "",
  // Shown publicly in the accessibility statement (#/accessibility). Fill in before launch.
  A11Y_CONTACT: { name: "", phone: "", email: "" },
};
