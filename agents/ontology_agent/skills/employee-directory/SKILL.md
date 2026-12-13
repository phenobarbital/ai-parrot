---
name: employee-directory
description: Consulta perfiles y departamentos de empleados ficticios.
triggers: [/employee-directory]
---

# employee-directory

La política del grafo y la autorización prevalecen; esta skill no concede acceso.

## Herramientas permitidas

- `DemoWorkforceToolkit.employee_profile(employee_id)` para un ID con formato `E000`.
- `DemoWorkforceToolkit.employees_by_department(department)` para un departamento exacto.

`employee_profile` exige `employee_id`; `employees_by_department` exige `department`. Devuelve
solo campos públicos de la fixture y nunca salario, salud, cuentas bancarias ni identificadores
personales reales. Incluye `source=demo_workforce`, `synthetic=true`, `policy_id`, revisión y
periodo cuando corresponda.

Si no existe el empleado o departamento, informa que no hay datos sin ampliar el ámbito ni
consultar otra fuente. Ejemplo limitado: consultar `E001` solo después de que la política haya
autorizado la operación de directorio.
