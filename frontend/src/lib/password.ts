// What the server enforces on every password it accepts, in the user's words.
//
// One constant, because the rule is one rule: registration, reset and change all
// validate against the same policy server-side (schemas.auth.NewPassword), so the
// three forms must not describe it three different ways. This text is a promise
// about the server's behaviour, not a second implementation of it — nothing here
// validates anything.
export const PASSWORD_RULE =
  'At least 12 characters. Cannot be a common or breached password.'
