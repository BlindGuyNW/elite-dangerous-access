"""Independent exact-type and nested ledger mutation regression cases."""
import unittest, random
from native.current_literal_projection import _ledger,_ledger_matches
from native.current_focus_literal_metadata import _role_snapshot,_roles_match,_Literal
from native.module_watch import ModuleWatchReads

def fixture():
 x=object.__new__(ModuleWatchReads);x.count=4;x.saved={(1,1,2,3,4):b"a",(4,2,3,4,5):b"bc"};x.modules={(4,1):b"z"};x.objects={(8,9,((0,1),(1,2))):{(0,1):b"a",(1,2):b"bc"}};return x
class Compare(unittest.TestCase):
 def test_random_mutations_compare_original(self):
  for seed in range(240):
   r=random.Random(seed);x=fixture();s=_ledger(x);m=seed%12
   if m==0:x.saved=dict(reversed(list(x.saved.items())))
   elif m==1:x.count=True
   elif m==2:x.saved[(1,1,2,3,4)]=b"b"
   elif m==3:x.modules={(4.0,1):b"z"}
   elif m==4:x.objects[next(iter(x.objects))]=dict(reversed(list(next(iter(x.objects.values())).items())))
   elif m==5:x.objects[next(iter(x.objects))][(0,1)]=bytearray(b"a")
   elif m==6:x.saved={tuple(list(k)):bytes(bytearray(v)) for k,v in x.saved.items()}
   elif m==7:x.saved[(r.randrange(10,1000),1,2,3,4)]=b"a"
   elif m==8:x.saved.pop(next(iter(x.saved)))
   elif m==9:x.saved[(1,1,2,3,4)]=b"aa"
   elif m==10:x.objects={(8,9,((False,1),(1,2))):{(0,1):b"a",(1,2):b"bc"}}
   else:x.modules={}
   try:old=_ledger(x)==s
   except (ValueError,TypeError):old=False
   self.assertEqual(_ledger_matches(x,s),old,(seed,m))
 def test_roles_nested_alias_and_exact_types(self):
  role=_Literal(1,((1,40,2,3,4),),bytes(40),(2,1,3,4,5),b"a","{}");s=_role_snapshot((role,))
  for value in (((1,40,2,3,4),),((True,40,2,3,4),),([1,40,2,3,4],),((1.0,40,2,3,4),)):
   x=_Literal(1,value,bytes(40),(2,1,3,4,5),b"a","{}")
   try:old=_role_snapshot((x,))==s
   except (ValueError,TypeError):old=False
   self.assertEqual(_roles_match((x,),s),old)
if __name__=="__main__":unittest.main(verbosity=2)
