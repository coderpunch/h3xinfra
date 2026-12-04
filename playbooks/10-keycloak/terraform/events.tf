# Events of the application realm and the master realm.
#
# The jboss-logging listener writes each error event as a WARN line to the
# Keycloak log. Loki alert rules in the private repository read these lines.
# The listener gets all events. The settings below do not change these lines.
#
# The database stores the event types in stored_event_types and all admin
# events. The admin console shows them in *Events*. See README.md, section
# "Event records".

locals {
  # Event types that the database stores. Use the names of the Keycloak
  # EventType enum. Keycloak ignores an unknown name and stores no event of
  # that type. The two realms use this list and one database.
  stored_event_types = [
    # Sign-in and sign-out. LOGIN_ERROR is not in the list. A client without
    # an account can cause many failed sign-ins, and each stored event stays
    # in the database for 90 days. The log has each failed sign-in at WARN.
    "LOGIN",
    "LOGOUT",
    "IMPERSONATE",
    # Changes to passwords, OTP devices and other credentials. Keycloak 26
    # also sends the old types UPDATE_PASSWORD, UPDATE_TOTP and REMOVE_TOTP.
    # The new types cover them.
    "UPDATE_CREDENTIAL",
    "REMOVE_CREDENTIAL",
    "UPDATE_EMAIL",
    # Password reset and actions e-mails.
    "SEND_RESET_PASSWORD",
    "RESET_PASSWORD",
    "EXECUTE_ACTIONS",
    # Brute-force lockouts. The log does not show these events.
    "USER_DISABLED_BY_TEMPORARY_LOCKOUT",
    "USER_DISABLED_BY_PERMANENT_LOCKOUT",
    # Dynamic client registration.
    "CLIENT_REGISTER",
    "CLIENT_UPDATE",
    "CLIENT_DELETE",
  ]

  # Keycloak deletes stored events after 90 days (value in seconds). This
  # value does not apply to admin events. Keycloak keeps admin events until
  # an administrator deletes them.
  events_expiration_seconds = 90 * 24 * 60 * 60
}

resource "keycloak_realm_events" "main" {
  realm_id = keycloak_realm.main.id

  events_listeners = ["jboss-logging"]

  events_enabled      = true
  enabled_event_types = local.stored_event_types
  events_expiration   = local.events_expiration_seconds

  # Admin events without the representation. The representation can contain
  # secret values, for example a client secret or a new password.
  admin_events_enabled         = true
  admin_events_details_enabled = false
}

# The master realm is built-in. Terraform does not manage it as a
# keycloak_realm resource. This resource changes only its event settings.
# The master realm holds the admin account. Thus, its sign-ins and admin
# events are important records.
resource "keycloak_realm_events" "master" {
  realm_id = "master"

  events_listeners = ["jboss-logging"]

  events_enabled      = true
  enabled_event_types = local.stored_event_types
  events_expiration   = local.events_expiration_seconds

  admin_events_enabled         = true
  admin_events_details_enabled = false
}
