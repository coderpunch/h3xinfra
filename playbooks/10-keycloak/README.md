# Keycloak realm

This directory contains the Terraform module, its tests and a
plan-only playbook. Install Keycloak, its database and the route
separately. Verify the server and database before you run the plan.

## Realm

Use a trusted Ansible controller. Verify the NAS mount and the
[Terraform state](#terraform-state) first. The realm and its state
stay separate from the cluster resources.

1. Verify the Keycloak URL and the access rule for the controller.
   Check the target realm, client names and group names.
2. Run `playbooks/10-keycloak/realm.yml` with the protected inventory
   and one fork. The play renders `terraform.tfvars.json` with mode
   `0600`. It runs `terraform init` and `terraform plan`.
   The play can show plan details. Keep the output private.
   Never send a plan, variable file or state file to a log.
3. Check `Plan the Terraform configuration`. It reports `ok` for no
   change. For a source move, stop if it reports `changed` or fails.
   Never apply a plan to correct a source move.
4. Only the owner can authorize a realm change. Review the intended
   effect on each client, group, user, role and flow before a separate
   change. The node stack has no realm task.

Use the tag `keycloak-tfvars` only to prepare the variables for
an approved import. See [Groups and memberships](#groups-and-memberships).

## Configuration

Supply the `keycloak` variable on the `k8s` host in the
[protected inventory](../../inventory/README.md).
The play needs the issuer URL, administrative credentials, realm name,
display name and SMTP settings. Supply the client and group lists.
Keep the administrator password, SMTP credentials and confidential
client secrets encrypted. Check that each client uses the same value
as its application.

### Adding an OIDC client

The default for clients is `access_type: CONFIDENTIAL`. A confidential client
must have an encrypted `client_secret`. Browser/CLI clients can opt into
`access_type: PUBLIC` with `pkce_code_challenge_method: S256`. Public clients
must not have a `client_secret`.

If you set `groups_claim: true` on a client, the layer adds a group membership
mapper. The mapper puts short group names in ID tokens, access tokens and
userinfo. The default value is false. Thus, this setting does not change the
current clients. With short names, subgroups that have the same name under
different parents give the same group name. Thus, use unique names for RBAC
bindings.

`audiences` is a list of other client IDs. For each one, the layer adds an
audience mapper. Thus, the access tokens of this client carry that client in
`aud`. A resource server that checks the audience (for example an MCP server or
an Envoy Gateway JWT policy) can then accept the tokens. ID tokens do not get
the audience.

If you set `optional_scopes`, it is the complete list of optional client
scopes of the client. It replaces the realm defaults. When you add a public
client, review this list. Keep `k8s-cluster` exclusive to the confidential
`k8s-mcp` exchanger. The scope stays optional. A client requests it only
during the exchange.

To allow Open WebUI to call Kubernetes MCP, add these fields to its current client:

```yaml
audiences: ["k8s-mcp"]
optional_scopes: ["address", "phone", "offline_access", "microprofile-jwt"]
```

Set the complete optional-scope list of the exchanger on its current client:

```yaml
optional_scopes: ["address", "phone", "offline_access", "microprofile-jwt", "k8s-cluster"]
```

The exchanger still needs confidential client authentication and
`standard_token_exchange_enabled: true`. The ordinary access token of Open
WebUI carries `k8s-mcp`. The exchanged token carries the `kubernetes` audience
and Kubernetes groups. The public client must not receive `k8s-cluster`.

#### Migrating the existing Open WebUI/MCP resources

The state migration of the owner completed on 2026-11-13. The audience mapper
and both optional-scope assignments keep their original IDs at the generic
`client_audiences["openwebui:k8s-mcp"]`, `clients["openwebui"]` and
`clients["k8s-mcp"]` addresses. The retired Open WebUI self-audience mapper
is gone. A new full Keycloak plan showed no changes and no drift. Thus, the
current source does not contain the three temporary address moves.

The Open WebUI audience mapper keeps its installed display name
`k8s-mcp-audience`. Other audience pairs keep the `audience-<client>` name
pattern. The [mapper update implementation](https://github.com/keycloak/keycloak/blob/26.8.2/model/jpa/src/main/java/org/keycloak/models/jpa/ClientAdapter.java#L460-L474)
of Keycloak 26.8.2 updates the configuration but keeps the name. Thus, a
rename stays in every plan. Do not delete and recreate the mapper to change
its name.

State convergence does not prove a successful browser sign-in or MCP
exchange. Those user-session checks are still open. To restore an older
state, use its [compatible historical source](#terraform-state). That source
also contains the retired moves. Do this before you review the update to the
current source. Other checkouts that share this NAS state are not separate
deployments. The current mocked tests still enforce client authentication,
mapper names and token claims, and complete optional-scope assignments.

Example: a public PKCE client for MCP clients on a workstation (RFC 8252). For
an `http` loopback redirect (`localhost`, `127.0.0.1`, `[::1]`), Keycloak
ignores the port. Thus, one entry accepts every port:

```yaml
- name: "mcp-clients"
  access_type: "PUBLIC"
  pkce_code_challenge_method: "S256"
  redirect_uris:
  - "http://localhost/callback"
  - "http://127.0.0.1/callback"
  groups_claim: true
  audiences: ["k8s-mcp"]
  optional_scopes: ["offline_access"]
```

To add a client, do these steps:

1. Append an entry to `keycloak.clients` in the inventory file:

   ```yaml
   keycloak:
     clients:
     - name: "openwebui"
       client_secret: !vault |
         $ANSIBLE_VAULT;1.1;AES256
         ...
       root_url: "https://chat.app.example.com"
       redirect_uris:
       - "https://chat.app.example.com/oauth/oidc/callback"
       web_origins:
       - "https://chat.app.example.com"
   ```

   If you do not set `web_origins`, a new client gets no CORS origins. To
   allow the origins of all `redirect_uris`, set `web_origins: ["+"]`.
   Terraform rejects `"*"`.

2. Follow [Realm](#realm). Check that the plan changes only this client.
   Verify the client after the owner completes the change.

Consumers can then use this value:

```
oidc_issuer_url: "{{ keycloak.issuer_url_base }}/realms/{{ keycloak.realm.name }}"
```

### Groups and memberships

`keycloak.groups` declares realm groups. Each group can get client roles and
members. The default is `[]`. With the default, Terraform manages no extra
groups.

```yaml
keycloak:
  clients:
  - name: "reports-cms"
    client_secret: !vault |
      ...
    redirect_uris:
    - "https://reports.app.example.com/oauth2/callback"
    client_roles: ["report-editor", "report-publisher"]
  groups:
  - name: "report-editors"
    client_roles:
      reports-cms: ["report-editor"]
  - name: "report-publishers"
    client_roles:
      reports-cms: ["report-publisher"]
    members: ["alice"]
```

These are the fields:

| Field          | Default | Purpose |
|----------------|---------|---------|
| `name`         | —       | Top-level group name. It must be unique and must not contain `/`. |
| `client_roles` | `{}`    | Client name → role names. Each role must be in the `client_roles` of that client. |
| `members`      | `[]`    | Lowercase usernames of users that exist and are enabled. |

The role mappings are authoritative. Terraform sets the role mappings of a
declared group to exactly its `client_roles` (`exhaustive = true`). It removes
a role that someone added in the admin console. A group with no
`client_roles` has no role mappings. Thus, the inventory is the complete
role grant of each declared group.

The memberships are additive. Terraform adds each member to the group
(`keycloak_user_groups` with `exhaustive = false`). It does not change the
other groups of the user, for example `k8s-admins`. When you remove a user
from `members`, Terraform removes only that membership. When you remove a
group, Terraform deletes the group, and all of its members lose it.

Thus, `members` is a minimum, not the full member list. Terraform never
removes a member that `members` does not list, for example a user that
someone added in the admin console. `terraform plan` does not show such a member as drift.
Check the *Members* tab of each declared group to see who has its roles.

Terraform does not create users. It looks up each member by exact username.
The plan fails with `user with username <name> not found` when the user does
not exist. It also fails when the user is disabled. On a new realm, Terraform
reads the users only during apply. Thus, add members only after the users
exist.

`keycloak.groups` must not contain `k8s-admins` or `k8s-viewers`.
`terraform/kubernetes_oidc.tf` manages them. A Keycloak admin assigns their
members in the admin console.

A group with the same name can already exist in Keycloak, for example from
an older playbook. Then the apply fails, because Keycloak rejects a second
top-level group with that name. There are two ways to fix it:

- Delete the group in the admin console. Then apply the realm. Terraform
  creates the group again with only the declared roles and members. The old
  members lose the group roles until the apply ends.
- Import the group. This keeps the group id and its members.

To import a group, do these steps:

1. Add the group to `keycloak.groups` in the inventory.
2. Render `terraform.tfvars.json` without a Terraform run:

   ```sh
   ansible-playbook playbooks/10-keycloak/realm.yml --tags keycloak-tfvars --forks 1
   ```

   The tag runs only the tasks that create the Terraform directories and
   render the file. An older `terraform.tfvars.json` has no `groups`. With
   that file, the import fails with "Configuration for import target does not
   exist".
3. Find the group id in the admin console (*Groups* → the group → the id in
   the URL).
4. Import the group. Run these commands in `playbooks/10-keycloak/terraform`:

   ```sh
   terraform init
   terraform import -var-file=terraform.tfvars.json \
     'keycloak_group.groups["report-editors"]' '<realm>/<group-id>'
   ```

5. Open the *Members* tab of the group. Remove every user that `members` does
   not list. Terraform does not remove them.
6. Follow [Realm](#realm). Check the role mappings and members before
   the owner approves the change.

`tests/test_groups.py` runs all local `*.tftest.hcl` files together with a
mocked provider. `groups.tftest.hcl` covers groups and memberships.
`oidc_clients.tftest.hcl` covers client authentication and claims. The script
copies only the necessary module definitions into a temporary directory. It
does not load deployment state, a backend or generated tfvars.

### Password reset

Keycloak sends the reset link of the *Forgot password* page through the realm
SMTP server (`keycloak.realm.smtp`). The built-in `reset credentials` flow
trusts that e-mail alone. Its *Reset OTP* step also makes the user enroll a
new OTP device. Thus, a person who can read or redirect the realm e-mail can
take an account.

For the application realm, Terraform binds the flow `reset-credentials-otp`
(`terraform/reset_credentials.tf`). The flow has these steps:

1. The user gives the username or the e-mail address.
2. Keycloak sends the reset link to the e-mail address of the user.
3. The user opens the link.
4. If the user has an OTP credential, the user must give a valid OTP code.
5. The user sets a new password.

The flow never removes or replaces an OTP credential. Failed OTP codes count
for the brute-force detection of the realm.

A person who controls the mail path can ask for many reset links and try OTP
codes. From the fifth failure, the brute-force detection locks the user after
each failure. The lock increases by 1 minute each 5 failures, to a maximum of
15 minutes. This limits a person to approximately 140 tries on the first day
and 96 tries on each day after that, for each user.

The realm sends its events to the `jboss-logging` listener
(`terraform/events.tf`). Keycloak adds this listener to each new realm.
Terraform keeps it in the configuration. Keycloak writes each error event to
the pod log at `WARN`. Alloy sends the pod logs to Loki. Loki alert rules in
the private repository read these lines:

- `RESET_PASSWORD_ERROR` with `error="invalid_user_credentials"`: a wrong OTP
  code in the reset flow.
- `error="user_temporarily_disabled"`: a sign-in or reset attempt on a user
  that the brute-force detection locked.

Keycloak gives all events to the listener. The event store of the database
(`events_enabled`, `enabled_event_types`) does not change the log lines.
Keycloak logs success events at `DEBUG`. Thus, the log does not show the
lockout event (`USER_DISABLED_BY_TEMPORARY_LOCKOUT`). Only the next attempt on
the locked user shows the lockout. The database stores the lockout event (see
"Event records").

CAUTION: Keep `jboss-logging` in `events_listeners`. Without it, the Loki
alerts get no lines. Do not set `spi-events-listener--jboss-logging--*`,
`log`, `log-level` or `log-console-*` on the Keycloak CR. These options can remove
the lines or change their format. `test_realm_events.py` checks the CR
template.

A user without an OTP credential cannot reset the password with this flow.
This also applies to a user with only a WebAuthn credential. After the reset
link, Keycloak shows "Your account has no OTP device. Ask an administrator to reset your password."
The account does not change.

Before you deploy this flow, find the users without an OTP credential. In the
admin console, open *Users* → the user → *Credentials*. A user with OTP has an
`otp` credential. Ask each user without OTP to add an authenticator
application in the account console.

WARNING: Do not send a reset e-mail to a user without OTP. Do not send an
actions e-mail with *Update Password*, *Configure OTP* or *WebAuthn Register*
to a user. These e-mails go through the same mail path. An actions e-mail
does not use the reset flow. A person who controls the mail path can then set
the password and enroll an OTP device, also for a user with OTP.

To reset the password of a user without OTP, do these steps in the admin
console:

1. Verify the identity of the user through a channel other than e-mail, for
   example by phone.
2. Open *Users* → the user → *Credentials*.
3. Click *Reset password*.
4. Set a temporary password. Keep *Temporary* on.
5. Give the temporary password to the user through a channel other than
   e-mail.
6. Open *Details*. Add *Configure OTP* to *Required user actions*.
7. Click *Save*.

At the next sign-in, Keycloak asks the user for a new password and an OTP
device. Use these steps also to give a new user access.

The MFA module (`terraform/modules/mfa-flow`) binds the flow. Its bindings
resource sets all flow bindings of the realm. When the provider creates a
second bindings resource for a realm, it sets the browser flow back to
`browser`. Thus, keep one `keycloak_authentication_bindings` resource for each
realm. The module binds the reset flow only after all steps of the flow exist.
A partial flow can reset a password without the OTP check. Terraform does not
change the reset flow of the master realm.

`reset_credentials.tftest.hcl` checks the steps of the flow with a mocked
provider. `test_reset_credentials.py` checks the binding in `mfa.tf`.

### Master realm

Terraform manages only the MFA browser flow (`mfa.tf`) and the event settings
(`events.tf`) of the built-in `master` realm. It does not manage the other
realm settings. Thus, it does not turn on brute-force detection there. Turn it
on one time in the admin console: *master* realm → *Realm settings* →
*Security defenses* → *Brute force detection*. Do not import the realm into
Terraform. If you import it, Terraform manages every master realm setting.

A lockout of the admin user also stops the Terraform sign-in (password grant
on `admin-cli`). The admin route rule keeps the master realm behind
`keycloak.ingress.trusted_setup_ips`. Thus, only allowed sources can cause a
lockout. The password grant cannot send a second factor. Thus, do not require
OTP for the admin user that Terraform uses.

### Event records

Terraform turns on the event store of the application realm and of the
`master` realm (`terraform/events.tf`). Keycloak writes the events to its
database. To see them, open the admin console. Select the realm. Then open
*Events*. The *User events* tab shows the stored event types. The *Admin
events* tab shows the changes that administrators and Terraform make.

The database stores only these event types (`stored_event_types`):

- Sign-in and sign-out: `LOGIN`, `LOGOUT` and `IMPERSONATE`.
- Credential changes: `UPDATE_CREDENTIAL`, `REMOVE_CREDENTIAL` and
  `UPDATE_EMAIL`.
- Password reset and actions e-mails: `SEND_RESET_PASSWORD`,
  `RESET_PASSWORD` and `EXECUTE_ACTIONS`.
- Brute-force lockouts: `USER_DISABLED_BY_TEMPORARY_LOCKOUT` and
  `USER_DISABLED_BY_PERMANENT_LOCKOUT`.
- Dynamic client registration: `CLIENT_REGISTER`, `CLIENT_UPDATE` and
  `CLIENT_DELETE`.

The database does not store failed sign-ins (`LOGIN_ERROR`). A client without
an account can cause a failed sign-in, also with an unknown username. Each
stored event stays in the database for 90 days. Thus, many requests can fill
the database volume. The `jboss-logging` listener writes each failed sign-in
to the log at `WARN`. Loki keeps these lines. The two realms use one database.
Thus, the `master` realm also does not store failed sign-ins.

The token events, for example `CODE_TO_TOKEN` and `REFRESH_TOKEN`, are not in
the list. There are many of them, and they do not show a new sign-in. Each
Terraform run signs in to the `master` realm. Thus, each run adds a `LOGIN`
event with the client `admin-cli`.

Keycloak deletes a stored event after 90 days (`events_expiration`). This
value does not apply to admin events. The provider has no argument for the
expiration of admin events. Thus, Keycloak keeps them until an administrator
deletes them. Keycloak records an admin event only for a change, not for a
read. Thus, there are few admin events.

The admin events do not include the representation
(`admin_events_details_enabled = false`). The representation is the JSON body
of the change. It can contain secret values, for example a client secret or a
new password.

The event store does not change the log. The `jboss-logging` listener writes
error events at `WARN`. It writes success events and admin events at `DEBUG`.
Thus, Loki gets no lines for a successful sign-in or an admin change. Read
these records in the admin console or through the admin API.

`realm_events.tftest.hcl` checks the event settings of the two realms with a
mocked provider.

## Terraform state

`terraform/backend.tf` configures a `local` backend at
`/h3xinfra/state/keycloak/terraform.tfstate`. This path is on the NAS mount at
`/h3xinfra` on the Ansible controller. Thus, workspace clones share the same
state. `realm.yml` creates the state directory before Terraform runs. It
runs `terraform init` on each run. Stop if the expected state is absent.

The MFA and Open WebUI/MCP migrations are complete. The current source does
not need their old address moves. Before you restore an older state, pause the
normal applies. Then use the recorded compatible source revision with the
migrations for that backup. The Git history keeps the pre-cleanup moves. Use
an isolated recovery checkout. Do not replay the historical stack or overwrite
the adopted state only to retire compatibility code. Review the state update
before you start the automation again. Unexpected flow, client or
authentication changes are a stop condition. Keep the recovery copy intact.
The age of the copy is not a reason to keep retired bridges in the normal
deployment configuration.

`realm.yml` renders a new `terraform.tfvars.json` file at each run.

The file contains plaintext secrets. Keep `terraform.tfvars.json` only on the Ansible controller. Git already ignores it.


