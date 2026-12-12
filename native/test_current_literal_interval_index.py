"""Portable invented cold compiler checks; no saved capture or baseline copy."""
from unittest.mock import patch
import json,random,struct,unittest
from native import current_focus_literal_metadata as module
from native.fixtures.current_literal_index_test_fixture import fixture

def overlaps(left,right):return left[0]<right[1] and right[0]<left[1]

class LiteralIntervalIndexTests(unittest.TestCase):
    def setUp(self):
        deny=patch('subprocess.Popen',side_effect=AssertionError('process_forbidden'));deny.start();self.addCleanup(deny.stop)
    def compile(self,**kw):
        s,c,r,report,peer=fixture(**kw)
        return module.compile_literal_metadata(r,report,c)
    def test_exact_boundary_duplicate_order_and_old_overlap_predicate(self):
        nodes=(100,200)
        records=(((120,124),'left_touch'),((123,125),'partial'),((124,128),'exact'),
            ((124,128),'duplicate'),((128,130),'right_touch'),((0,1000),'contains'),
            ((225,226),'inside_second'),((125,125),'zero'),((126,125),'reversed'))
        expected={n:tuple(v for interval,v in records if overlaps(interval,(n+24,n+28)))for n in nodes}
        self.assertEqual(module._literal_word_index(nodes,records),expected)
        self.assertEqual(expected[100],('partial','exact','duplicate','contains','zero','reversed'))
    def test_fixed_seed_random_footprints_match_independent_predicate(self):
        rng=random.Random(78105)
        for _ in range(200):
            nodes=tuple(sorted(rng.sample(range(1000),rng.randint(1,30))))
            records=[((x,x+rng.randint(1,300)),i)for i,x in enumerate(rng.sample(range(1000),60))]
            records+=records[:5];rng.shuffle(records)
            expected={n:tuple(v for interval,v in records if overlaps(interval,(n+24,n+28)))for n in nodes}
            self.assertEqual(module._literal_word_index(nodes,records),expected)
    def test_actual_compiler_issues_two_literals_and_keeps_all_known_alias_owners(self):
        for alias in (False,True):
            cap=self.compile(alias=alias);roles={r.literal:r for r in cap._roles}
            self.assertEqual(set(roles),{b'symbol',b'other'})
            self.assertEqual(len(roles[b'symbol'].owners),2 if alias else 1)
            self.assertEqual(len(roles[b'other'].owners),1)
            self.assertEqual(cap.owner_count,3 if alias else 2)
            record=cap.to_record();self.assertFalse(record['product_eligible'])
            self.assertFalse(record['literal_metadata_source']['opaque_native_meaning_verified'])
    def test_nonliteral_partial_overlap_and_unknown_owner_stay_unsupported(self):
        header=struct.pack('<QQQIIII',0x44000000,0,0,20,0x123456,6,0)
        for key in ((0x43000017,2,0x45000100,0x43000017,2),
                    (0x43000018,4,0x45000100,0x43000018,4),
                    (0x46000000,8,0x43000018,0x46000000,8)):
            raw=header[key[0]-0x43000000:key[0]-0x43000000+key[1]]if key[0]<0x44000000 else bytes(key[1])
            cap=self.compile(extra=((key,raw),));bad=next(v for v in json.loads(cap._unsupported_json)if v['node']=='0x43000000')
            self.assertNotIn(0x43000000,{r.node for r in cap._roles})
            self.assertIn('nonliteral_read_overlap'if key[0]<0x44000000 else 'owner_slot_overlap',bad['reasons'])
            self.assertIn(0x43000100,{r.node for r in cap._roles})
    def test_duplicate_physical_protection_records_count_unknown_alias_separately(self):
        key=(0x43000000,40,0x45000100,0x43000000,40)
        raw=struct.pack('<QQQIIII',0x44000000,0,0,20,0x123456,6,0)
        cap=self.compile(extra=((key,raw),));bad=next(v for v in json.loads(cap._unsupported_json)if v['node']=='0x43000000')
        self.assertIn('other_protected_role_overlap',bad['reasons'])
        self.assertIn('unclassified_full40_owner',bad['reasons'])
        self.assertEqual({r.literal for r in cap._roles},{b'other'})
    def test_value_owner_alias_cannot_be_reclassified_as_name_metadata(self):
        cap=self.compile(value_owner=True);bad=next(v for v in json.loads(cap._unsupported_json)if v['node']=='0x43000000')
        self.assertIn('value_string',bad['reasons']);self.assertEqual({r.literal for r in cap._roles},{b'other'})
    def test_source_raw_key_type_order_owner_and_protection_mutations_fail_before_index(self):
        for mode in ('raw','type','order','owner','protection'):
            s,c,r,report,p=fixture();io=r._io
            if mode=='raw':key=next(k for k in io.saved if k[0]==0x44000000);io.saved[key]=b'BROKEN'
            elif mode=='type':key=next(iter(io.saved));raw=io.saved.pop(key);io.saved[(float(key[0]),*key[1:])]=raw
            elif mode=='order':key=next(iter(io.saved));raw=io.saved.pop(key);io.saved[key]=raw
            elif mode=='owner':key=next(k for k in io.saved if k[0]==0x43000000);raw=io.saved.pop(key);io.saved[(key[0],key[1],key[2]+8,*key[3:])]=raw
            else:r._original._protected+=((0x43000000,0x43000028),)
            with self.subTest(mode=mode),patch.object(module,'_literal_word_index')as lookup:
                with self.assertRaises(Exception):module.compile_literal_metadata(r,report,c)
                lookup.assert_not_called()
    def test_persistent_mutation_during_index_build_still_fails_final_source_guard(self):
        s,c,r,report,p=fixture();key=next(k for k in r._io.saved if k[0]==0x44000000)
        original=module._literal_word_index;changed=[]
        def mutate(*args):
            value=original(*args)
            if not changed:r._io.saved[key]=b'BROKEN';changed.append(True)
            return value
        with patch.object(module,'_literal_word_index',side_effect=mutate):
            with self.assertRaises(Exception)as caught:module.compile_literal_metadata(r,report,c)
        self.assertTrue(changed);self.assertIn('source',str(caught.exception))

if __name__=='__main__':unittest.main()
