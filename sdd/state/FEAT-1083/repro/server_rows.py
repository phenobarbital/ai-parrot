import asyncio, uuid
import parrot_formdesigner
from parrot_formdesigner.version import __version__
from parrot_formdesigner.core.schema import *
from parrot_formdesigner.core.types import FieldType as T
from parrot_formdesigner.core.constraints import *
from parrot_formdesigner.services.validators import FormValidator
print("formdesigner", __version__, parrot_formdesigner.__file__)
F=FormField
def form(req_arr=False, cond=False):
    dep=DependencyRule(conditions=[FieldCondition(field_id="item",operator="eq",value="other")],effect="show") if cond else None
    kids=[F(field_id="item",field_type=T.TEXT,label="Item",required=True),
          F(field_id="value",field_type=T.NUMBER,label="Value",required=True,constraints=FieldConstraints(min_value=0),depends_on=dep)]
    return FormSchema(form_id="f",title="t",sections=[FormSection(section_id="s",title="s",fields=[
      F(field_id="n",field_type=T.INTEGER,label="How many"),
      F(field_id="sales",field_type=T.ARRAY,label="Sales",required=req_arr,constraints=FieldConstraints(min_items=1,max_items=3),
        item_template=F(field_id="sale",field_type=T.GROUP,label="Sale",children=kids))])])
async def main():
    v=FormValidator()
    cases={"ok 2 rows":{"n":2,"sales":[{"item":"a","value":1},{"item":"b","value":2}]},
     "required child missing":{"n":1,"sales":[{"item":"a"}]},
     "empty rows":{"n":1,"sales":[{}]},
     "bad type + below min":{"n":1,"sales":[{"item":"a","value":"abc"},{"item":"b","value":-5}]},
     "unknown key in row":{"n":1,"sales":[{"item":"a","value":1,"junk":9}]},
     "count mismatch n=3 rows=1":{"n":3,"sales":[{"item":"a","value":1}]},
     "too many":{"n":4,"sales":[{"item":"a","value":1}]*4}}
    for k,d in cases.items():
        r=await v.validate(form(),d); print(f"{k:28} valid={r.is_valid} errors={r.errors} sanitized={r.sanitized_data} extra={r.extra_data}")
    try:
        r=await v.validate(form(cond=True),cases["empty rows"]); print("cond inside row",r.is_valid,r.errors)
    except Exception as e: print("cond err",repr(e))
asyncio.run(main())
