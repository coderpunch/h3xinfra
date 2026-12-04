# Mocked-provider tests for the realm events (terraform/events.tf).
# test_groups.py copies the module files and this file to a temporary
# directory and runs `terraform test` there. No Keycloak is contacted.

mock_provider "keycloak" {}

variables {
  keycloak_url            = "https://keycloak.example.invalid"
  keycloak_admin_username = "test"
  keycloak_admin_password = "FAKE_TEST_PASSWORD"
  realm_name              = "test"
}

run "realms_log_events_and_store_security_events" {
  # apply (mocked): the realm id is only known after apply.
  command = apply

  assert {
    condition     = keycloak_realm_events.main.realm_id == keycloak_realm.main.id
    error_message = "The main events configuration must belong to the application realm."
  }

  assert {
    condition     = keycloak_realm_events.master.realm_id == "master"
    error_message = "The second events configuration must belong to the master realm."
  }

  # The Loki alerts read the log lines of this listener.
  assert {
    condition = (
      keycloak_realm_events.main.events_listeners == toset(["jboss-logging"]) &&
      keycloak_realm_events.master.events_listeners == toset(["jboss-logging"])
    )
    error_message = "Both realms must send their events to the jboss-logging listener only."
  }

  # The database stores the sign-ins and the admin events.
  assert {
    condition = (
      keycloak_realm_events.main.events_enabled == true &&
      keycloak_realm_events.master.events_enabled == true &&
      keycloak_realm_events.main.admin_events_enabled == true &&
      keycloak_realm_events.master.admin_events_enabled == true
    )
    error_message = "Both realms must store login events and admin events."
  }

  # The representation of an admin event can contain secret values.
  assert {
    condition = (
      keycloak_realm_events.main.admin_events_details_enabled == false &&
      keycloak_realm_events.master.admin_events_details_enabled == false
    )
    error_message = "Admin events must not include the representation."
  }

  # Without a list, Keycloak stores many more event types, for example
  # CODE_TO_TOKEN.
  assert {
    condition = alltrue([
      for type in ["LOGIN", "LOGOUT", "UPDATE_CREDENTIAL", "REMOVE_CREDENTIAL", "USER_DISABLED_BY_TEMPORARY_LOCKOUT"] :
      contains(keycloak_realm_events.main.enabled_event_types, type) &&
      contains(keycloak_realm_events.master.enabled_event_types, type)
    ])
    error_message = "Both realms must store the sign-in, credential and lockout events."
  }

  # A client without an account can cause many failed sign-ins. The log has
  # these events at WARN.
  assert {
    condition = (
      !contains(keycloak_realm_events.main.enabled_event_types, "LOGIN_ERROR") &&
      !contains(keycloak_realm_events.master.enabled_event_types, "LOGIN_ERROR")
    )
    error_message = "The database must not store failed sign-ins (LOGIN_ERROR)."
  }

  assert {
    condition = alltrue([
      for type in ["CODE_TO_TOKEN", "REFRESH_TOKEN"] :
      !contains(keycloak_realm_events.main.enabled_event_types, type) &&
      !contains(keycloak_realm_events.master.enabled_event_types, type)
    ])
    error_message = "The database must not store the token events."
  }

  assert {
    condition = (
      keycloak_realm_events.main.events_expiration == 7776000 &&
      keycloak_realm_events.master.events_expiration == 7776000
    )
    error_message = "Keycloak must delete stored events after 90 days."
  }
}
