``expr`` tasks
==============

**Expr tasks** consist of a single `Python expression <https://docs.python.org/3/reference/expressions.html>`_. Running the task evaluates the expression and outputs the resulting value. Here's a trivial example of an expr task that will print `2` when run:

.. code-block:: toml

  [tool.poe.tasks.trivial-example]
  expr = "1 + 1"

.. code-block:: bash

  $ poe trivial-example
  Poe => 1 + 1
  2

**Expressions can:**

- use most Python expression constructs with the exception of yield, await, or named
  expressions
- use most builtin functions including all members of
  `this collection <https://github.com/nat-n/poethepoet/blob/main/poethepoet/helpers/python.py#L13>`_
- reference the |sys_module_link| module without having to specify it as an import
- access the task's arguments from `sys.argv`, in the same form as for :doc:`script tasks <script>`
- reference values of named args as Python variables with a Python type matching the configured arg type
- include environment variables as string values (empty if unset) that are injected into the expression
  using the usual templating syntax ``${...}``, including the :ref:`default and alternate value operators <parameter-expansion-operators>`

Available task options
----------------------

``expr`` tasks support all of the :doc:`standard task options <../options>`.

The following options are also accepted:

**imports** : ``list[str]`` :ref:`📖<Referencing imported modules in an expression>`
  A list of modules to import for use in the expression.

**assert** : ``bool`` :ref:`📖<Fail if the expression result is falsey>`
  If set to true and the result of the expression is found to be a falsey value then the task will fail with a non-zero return value.

**ignore_fail** : ``bool`` | ``list[int]``  :ref:`📖<Ignore task failure>`
  Return exit code 0 even if the task fails, or specify a list of task exit codes to ignore.


Referencing arguments and environment variables
-----------------------------------------------

The expression can reference environment variables using templating syntax as in :doc:`cmd<cmd>` tasks, and named arguments as Python variables in scope as in :doc:`script<script>` tasks.

.. code-block:: toml

  [tool.poe.tasks.venv-active]
  expr = """(
    f'{target_venv} is active'
    if ${VIRTUAL_ENV}.endswith(target_venv)
    else f'{target_venv} is not active'
  )"""
  args = [{ name = "target-venv", default = ".venv", positional = true }]

.. code-block:: sh

  $ poe venv-active poethepoet-LCpCQf8S-py3.10
  Poe => (
    f'{target_venv} is active'
    if ${VIRTUAL_ENV}.endswith(target_venv)
    else f'{target_venv} is not active'
  )
  poethepoet-LCpCQf8S-py3.10 is not active

In this example the ``VIRTUAL_ENV`` environment variable is templated into the expression using the usual templating syntax, and the ``target_venv`` argument is referenced directly as a variable.

Notice that the expression may be formatted over multiple lines, as in normal python code.

Templated variables always resolve to strings, including with the :ref:`default and alternate value operators <parameter-expansion-operators>`, so convert them as needed:

.. code-block:: toml

  [tool.poe.tasks.next-port]
  expr = "int(${PORT:-8000}) + 1"

Inside a string literal, including an f-string, a template is replaced by its value as text, so :toml:`expr = "f'{target_venv} in ${VIRTUAL_ENV}'"` also works. This isn't supported in bytes literals, or in raw strings when the value contains a quote or backslash.


Referencing imported modules in an expression
---------------------------------------------

By default the sys module is available to the expression which allows access to ``sys.argv`` or ``sys.platform`` among other useful values. However you can also reference any other importable Python module via the imports option as in the following example.

.. code-block:: toml

  [tool.poe.tasks.count-hidden]
  help    = "Count hidden files or subdirectories"
  expr    = "len(list(pathlib.Path('.').glob('.*')))"
  imports = ["pathlib"]


Fail if the expression result is falsey
---------------------------------------

The expression can be made to behave like an assertion that fails if the result is not truthy by providing the assert option. The task defined in the following example will
return non-zero if the result is False.

.. code-block:: toml

  [tool.poe.tasks.venv-active]
  expr   = "${VIRTUAL_ENV}.endswith(target_venv)"
  assert = true
  args   = [{ name = "target-venv", default = ".venv", positional = true }]


Referencing the result of other tasks in an expression
------------------------------------------------------

Expr tasks can reference the results of other tasks by leveraging the :doc:`uses <../../guides/composition_guide>` option.

.. code-block:: toml

  [tool.poe.tasks._get_active_session]
  cmd = "read_session --format json"

  [tool.poe.tasks.show-user]
  expr    = """(
    f"User: {json.loads(${SESSION_JSON})['User']}"
    if len(${SESSION_JSON}) > 2
    else "No active session."
  )"""
  uses    = { SESSION_JSON = "_get_active_session" }
  imports = ["json"]


Accessing free arguments via ``_extra_args``
--------------------------------------------

Free arguments are available inside expr tasks as the ``_extra_args`` variable — a ``list[str]``.

See the :ref:`forwarding-free-arguments-via-poe-extra-args` section of the args guide for details and examples.


.. |sys_module_link| raw:: html

   <a href="https://docs.python.org/3/library/sys.html" target="_blank">sys module</a>
