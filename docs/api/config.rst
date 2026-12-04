Configuration
=============

Settings resolve in one place, so the terminal application, the HTTP API and a
script agree on the defaults — which providers run, the database URL, the actor
name, and the escalation threshold.

The user's own configuration lives in two files under ``$GFA_CONFIG_DIR`` (else
``$XDG_CONFIG_HOME/guardianship`` on POSIX, ``%APPDATA%\\guardianship`` on
Windows):

``config.yaml``
   Hand-editable: the ordered **provider chain** and the non-secret model
   settings (URL, model name, timeout, token cap, JSON mode).

``secrets.env``
   Created by **you**, mode ``0600``, holding the API key. A file another local
   user could read is refused rather than quietly used.

.. seealso::

   :doc:`/configuration` in the user guide explains what each setting does and
   what leaves the machine; this page is the reference for the code that reads
   them.

Settings
--------

.. automodule:: guardianship_fiduciary_accounting.settings
   :members: Settings, load_env_file, DEFAULT_PROVIDERS, DEFAULT_SQLITE_URL, DEFAULT_ESCALATE_BELOW, LOW_CONFIDENCE
   :undoc-members:
   :show-inheritance:

The user's files
----------------

.. automodule:: guardianship_fiduciary_accounting.userconfig
   :members: ModelEndpoint, ModelSettings, UserConfig, resolve_endpoint, load_config, save_config, read_secrets, require_private, parse_env_file, default_config_dir, config_path, secrets_path, endpoint_host, is_local_endpoint, as_base_url, providers_from, ENV_CONFIG_DIR, DEFAULT_URL, DEFAULT_MODEL, DEFAULT_TIMEOUT, DEFAULT_MAX_TOKENS, DEFAULT_REASONING_EFFORT, DEFAULT_JSON_MODE
   :undoc-members:
   :show-inheritance:
