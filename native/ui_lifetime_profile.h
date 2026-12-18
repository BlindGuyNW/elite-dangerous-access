// Fixed-build, one-site-at-a-time UI lifetime research decoding.
// No Windows/process/debugger/input API. This header is NOT a live attachment
// profile until the host implements and validates its caller obligations.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <functional>
#include <map>
#include <set>
#include <stdexcept>
#include <string>
#include <string_view>
#include <tuple>
#include <utility>
#include <vector>

namespace elite_ui_lifetime {

static_assert(sizeof(void*)==8,"UI lifetime profiles require a 64-bit host");

inline constexpr char kBuild[] = "b1e9c86ca6c3d7ea693cc86972562cedd6251702b19d1e1565b37108378ae8ae";
inline constexpr uint64_t kImageSize = 0x64dc000, kMaxAddress = 0x7fffffffffff;
inline constexpr uint64_t kRegistry = 0x5fc60b0, kDescriptor = 0x610d070;
inline constexpr uint64_t kDescriptorVtable = 0x56bd1c0, kCallback = 0x47a5850;
inline constexpr uint64_t kManagerVtable = 0x5695230, kResourceVtable = 0x5694e38;
inline constexpr uint64_t kButtonVtable = 0x5694788, kHolderVtable = 0x51c30f0, kMovieVtable = 0x4e9a810;

enum class ProfileId { ResourceMovieBound, ResourceMovieRelease, ButtonTargets, ResourceDestructor };
struct Profile {
    ProfileId id;
    const char* name;
    uint64_t site_rva, gate_rva;
    const char* gate_hex;
};
inline const Profile& profile(ProfileId id) {
    static const std::array<Profile,4> profiles{{
        {ProfileId::ResourceMovieBound,"resource-movie-bound",0x460143d,0x4601416,
         "e8259316fc4c8bb424a80000004584ff4c8bbc24a00000004c8ba424e0000000488987a8030000744a"},
        {ProfileId::ResourceMovieRelease,"resource-movie-release",0x4584fa1,0x4584f88,
         "48399fa8030000741ce80ab41efc488b97a8030000488b4870e8fa261ffc48899fa8030000"},
        {ProfileId::ButtonTargets,"button-targets",0x45e896b,0x45e8951,
         "488b461848f7d0482187e0000000488b1b493bdf0f8538ffffff488b06488bceff5008"},
        {ProfileId::ResourceDestructor,"resource-destructor",0x4577b10,0x4577b10,
         "48895c24185556574883ec20488d0515d31101488bf9488901488d0568d51101488981e8000000"}
    }};
    for(const auto& p:profiles) if(p.id==id) return p;
    throw std::invalid_argument("ui_lifetime_unknown_profile");
}
inline ProfileId profile_id(std::string_view name) {
    for(const auto id:{ProfileId::ResourceMovieBound,ProfileId::ResourceMovieRelease,ProfileId::ButtonTargets,ProfileId::ResourceDestructor})
        if(name==profile(id).name) return id;
    throw std::invalid_argument("ui_lifetime_unknown_profile");
}
inline std::vector<uint8_t> gate_bytes(ProfileId id) {
    const std::string_view text=profile(id).gate_hex;
    auto nibble=[](char c)->unsigned { return c>='0'&&c<='9'?static_cast<unsigned>(c-'0'):static_cast<unsigned>(c-'a'+10); };
    std::vector<uint8_t> result;
    for(size_t i=0;i<text.size();i+=2) result.push_back(static_cast<uint8_t>((nibble(text[i])<<4)|nibble(text[i+1])));
    return result;
}

// The host obtains these from an already-proven owned #DB at the fixed site.
// This decoder checks RIP but cannot prove the debug-event provenance itself.
struct Registers { uint64_t rip=0,rax=0,rcx=0,rdx=0,rbx=0,rsi=0,rdi=0,r15=0; };
enum class Origin { Module, PointerSlot, AnchoredHeap, HitRegister };
enum class RegisterSource { None, Rcx, Rdi };
struct ReadRequest {
    Origin origin=Origin::Module;
    uint64_t address=0, size=0, owner_slot=0, owner=0, span=0;
    RegisterSource reg=RegisterSource::None;
    bool operator<(const ReadRequest& b) const {
        return std::tie(origin,address,size,owner_slot,owner,span,reg)<std::tie(b.origin,b.address,b.size,b.owner_slot,b.owner,b.span,b.reg);
    }
};
using Bytes = std::vector<uint8_t>;
using Read = std::function<Bytes(const ReadRequest&)>;
using Clock = std::function<uint64_t()>; // monotonic nanoseconds, host supplied
struct Limits { uint32_t max_reads=4096; uint64_t max_bytes=1048576, deadline_ns=0; };
struct Dependency { ReadRequest request; Bytes bytes; };
struct Component {
    uint64_t component=0,manager=0,handle=0,handle_slot=0,manager_slot=0,record=0,raw_handle=0;
    int32_t group_id=0;
    uint32_t vector_index=0;
};
struct Resource {
    uint64_t address=0,node=0,mask=0,holder=0,movie=0,metadata=0;
    int16_t priority=0;
    float order_value=0;
    uint8_t gate478=0,gate47c=0;
    bool target_mask_set=false,passes_resource_dispatch_gate=false;
};
struct Observation {
    ProfileId profile_id=ProfileId::ResourceMovieBound;
    uint64_t component=0,manager=0,resource=0,holder=0,movie=0,group=0;
    bool registry_membership_verified=false,all_group_pairs_read=false,dependency_recheck_complete=false;
    bool settled=false,retire_existing_binding=false,initialization_complete=false;
    uint32_t target_count=0;
    std::vector<Component> registered_components;
    std::vector<Resource> resources;
    // These are deliberately never promoted by this module.
    bool product_eligible=false,physical_generation_verified=false,lifetime_proven=false;
    bool atomic_snapshot=false,aba_excluded=false,active_input_owner_verified=false;
    bool input_delivery_verified=false,modal_order_verified=false,global_uniqueness_verified=false;
    bool pending_caller_identity_and_event_validation=true;
};
struct Result {
    bool accepted=false;
    // A failed sample can be a real teardown after scheduler unregistration,
    // not merely an unrelated object. Never silently keep a previous binding.
    // This applies to the host's research tracking, not arbitrary product input.
    bool caller_invalidate_tracked_bindings_required=true;
    std::string error;
    Observation observation;
    uint32_t read_count=0;
    uint64_t byte_count=0,elapsed_ns=0;
    std::vector<Dependency> dependencies;
};

namespace detail {
struct Failure : std::runtime_error { using std::runtime_error::runtime_error; };
[[noreturn]] inline void fail(const char* reason) { throw Failure(reason); }
inline void require(bool value,const char* reason) { if(!value) fail(reason); }
inline void range(uint64_t p,uint64_t n) { require(p>0&&p<=kMaxAddress&&n>0&&n<=kMaxAddress-p+1,"read_range_invalid"); }
inline void pointer(uint64_t p,bool nullable=false) { require((nullable||p!=0)&&p<=kMaxAddress&&(p&7)==0,"pointer_invalid"); }
template<class T> inline T scalar(const Bytes& b,size_t offset=0) {
    require(offset<=b.size()&&sizeof(T)<=b.size()-offset,"scalar_bounds");
    T value{};std::memcpy(&value,b.data()+offset,sizeof(T));return value;
}
inline uint64_t q(const Bytes& b,size_t offset=0) { return scalar<uint64_t>(b,offset); }
inline void lock(uint32_t value,bool readers) { require((value&0xf0000000U)==0&&(readers||value==0),"registry_lock_busy"); }

class Reads {
    const Read& read_;
    const Clock& clock_;
    Limits limits_;
    uint64_t base_,started_,last_;
    std::map<ReadRequest,Bytes> dependencies_;
    std::map<uint64_t,uint8_t> bytes_;
public:
    uint32_t count=0;
    uint64_t total=0;
    Reads(const Read& read,const Clock& clock,uint64_t base,Limits limits):read_(read),clock_(clock),limits_(limits),base_(base) {
        require(bool(read_)&&bool(clock_),"callbacks_missing");
        require(limits.max_reads>0&&limits.max_reads<=4096&&limits.max_bytes>0&&limits.max_bytes<=1048576,"limits_invalid");
        started_=last_=clock_();
        require(limits.deadline_ns>started_&&limits.deadline_ns-started_<=2000000000ULL,"deadline_invalid");
    }
    uint64_t check() {
        const auto n=clock_();require(n>=last_,"clock_reversed");last_=n;
        require(n<limits_.deadline_ns,"deadline_exceeded");return n-started_;
    }
    Bytes call(const ReadRequest& request) {
        check();range(request.address,request.size);
        require(request.size<=4096,"read_size_limit");
        require(count<limits_.max_reads,"read_budget_exceeded");
        require(request.size<=limits_.max_bytes-total,"byte_budget_exceeded");
        ++count;total+=request.size;
        Bytes raw;
        try { raw=read_(request); } catch(...) { fail("read_callback_failed"); }
        check();require(raw.size()==request.size,"short_read");
        const auto old=dependencies_.find(request);
        require(old==dependencies_.end()||old->second==raw,"dependency_changed");
        for(size_t i=0;i<raw.size();++i) {
            const auto key=request.address+i;const auto previous=bytes_.find(key);
            require(previous==bytes_.end()||previous->second==raw[i],"overlapping_dependency_changed");
            bytes_[key]=raw[i];
        }
        dependencies_.emplace(request,raw);return raw;
    }
    Bytes module(uint64_t rva,uint64_t size) {
        require(size>0&&rva<kImageSize&&size<=kImageSize-rva,"module_bounds");
        return call({Origin::Module,base_+rva,size});
    }
    void slot(uint64_t address,uint64_t expected) {
        pointer(address);pointer(expected);
        Bytes prior;
        for(unsigned i=0;i<8;++i) {
            const auto it=bytes_.find(address+i);require(it!=bytes_.end(),"owner_slot_not_discovered");prior.push_back(it->second);
        }
        require(q(prior)==expected,"owner_slot_wrong_value");
        require(q(call({Origin::PointerSlot,address,8}))==expected,"owner_slot_changed");
    }
    Bytes heap(uint64_t address,uint64_t size,uint64_t owner_slot,uint64_t owner,uint64_t span) {
        pointer(owner);range(owner,span);range(address,size);
        require(span<=1048576&&address>=owner&&size<=span&&address-owner<=span-size,"heap_outside_owner");
        require(address+size<=base_||address>=base_+kImageSize,"heap_overlaps_image");
        slot(owner_slot,owner);
        auto bytes=call({Origin::AnchoredHeap,address,size,owner_slot,owner,span});
        slot(owner_slot,owner);return bytes;
    }
    Bytes reg(uint64_t owner,uint64_t offset,uint64_t size,RegisterSource source) {
        pointer(owner);require(source!=RegisterSource::None,"register_source_missing");range(owner,0x818);
        require(offset<=0x818&&size<=0x818-offset,"register_resource_bounds");
        require(owner+0x818<=base_||owner>=base_+kImageSize,"register_owner_in_image");
        return call({Origin::HitRegister,owner+offset,size,0,owner,0x818,source});
    }
    void recheck() {
        const auto copy=dependencies_;
        // Every exact dependency is reread, including the separately recorded
        // pointer slots. This is a consistency check, never a game lock or ABA
        // exclusion. The callback must perform a fresh read on every call.
        for(auto it=copy.rbegin();it!=copy.rend();++it) call(it->first);
        check();
    }
    std::vector<Dependency> evidence() const {
        std::vector<Dependency> out;for(const auto& row:dependencies_) out.push_back({row.first,row.second});return out;
    }
};

inline std::vector<Component> discover(Reads& io,uint64_t base) {
    require(q(io.module(kDescriptor-8,8))==base+kDescriptorVtable&&q(io.module(kDescriptorVtable,8))==base+kCallback,"descriptor_type_mismatch");
    const auto header=io.module(kRegistry+0x30,16), locks=io.module(kRegistry+0x60,8);
    lock(scalar<uint32_t>(locks),true);lock(scalar<uint32_t>(locks,4),false);
    const auto group_count=q(header),groups=q(header,8),registry=base+kRegistry,descriptor=base+kDescriptor;
    require(group_count>=1&&group_count<=64,"group_count_bounds");pointer(groups);
    const auto group_data=io.heap(groups,group_count*40,registry+0x38,groups,group_count*40);
    std::set<uint64_t> arrays,records,handles,components,managers;
    std::vector<Component> result;
    int32_t previous_group=0;
    for(uint64_t gi=0;gi<group_count;++gi) {
        const auto row=groups+gi*40;const auto gid=scalar<int32_t>(group_data,static_cast<size_t>(gi*40));
        require(gi==0||gid>previous_group,"groups_not_signed_sorted");previous_group=gid;
        const auto pair_count=q(group_data,static_cast<size_t>(gi*40+0x18)),pairs=q(group_data,static_cast<size_t>(gi*40+0x20));
        require(pair_count<=128,"pair_count_bounds");pointer(pairs,pair_count==0);
        if(pair_count==0) continue;
        require(arrays.insert(pairs).second,"pair_array_duplicate");
        const auto pair_data=io.heap(pairs,pair_count*16,row+0x20,pairs,pair_count*16);
        uint64_t selected=0,selected_slot=0,previous_key=0;std::set<uint64_t> row_records;
        for(uint64_t pi=0;pi<pair_count;++pi) {
            const auto key=q(pair_data,static_cast<size_t>(pi*16)),record=q(pair_data,static_cast<size_t>(pi*16+8));
            pointer(key);pointer(record);require(pi==0||key>previous_key,"pairs_not_unsigned_sorted");previous_key=key;
            require(row_records.insert(record).second,"record_duplicate");
            if(key==descriptor) { selected=record;selected_slot=pairs+pi*16+8; }
        }
        if(selected==0) continue;
        require(records.insert(selected).second,"ui_record_duplicate_across_groups");
        const auto r=io.heap(selected+4,0x4c,selected_slot,selected,0x50);
        require(scalar<int32_t>(r)==gid&&q(r,4)==descriptor&&q(r,12)==registry+0x68,"record_backlinks_mismatch");
        lock(scalar<uint32_t>(r,0x44),false);lock(scalar<uint32_t>(r,0x48),true);
        for(const uint64_t offset:{uint64_t(0x18),uint64_t(0x30)}) {
            const bool dispatch=offset==0x30;
            const auto capacity=q(r,static_cast<size_t>(offset-4)),count=q(r,static_cast<size_t>(offset+4)),vector=q(r,static_cast<size_t>(offset+12));
            require(count<=capacity&&capacity<=128,"vector_bounds");pointer(vector,capacity==0);
            require(capacity!=0||vector==0,"zero_capacity_pointer");if(capacity) range(vector,capacity*8);
            const auto v=count?io.heap(vector,count*8,selected+offset+16,vector,count*8):Bytes{};
            for(uint64_t index=0;index<count;++index) {
                const auto h=q(v,static_cast<size_t>(index*8));if(h==0) continue;
                pointer(h);require(handles.insert(h).second,"handle_duplicate");
                const auto hslot=vector+index*8,raw=q(io.heap(h,8,hslot,h,8));
                const auto hgroup=static_cast<int32_t>(static_cast<uint32_t>(raw>>32));
                require((raw&1)==0&&((raw>>1)&7)==(dispatch?1ULL:2ULL)&&((raw>>4)&0x7ffffff)==index&&hgroup==gid,"handle_state_group_index_mismatch");
                if(!dispatch) continue;
                require(result.size()<128,"component_count_limit");
                const auto uslot=h+0xd0,u=q(io.heap(uslot,8,hslot,h,0xd8));pointer(u);
                require(q(io.heap(u,8,uslot,u,0x798))==base+kManagerVtable,"manager_type_mismatch");
                const auto cslot=u+0x760,c=q(io.heap(cslot,8,uslot,u,0x798));pointer(c);range(c,0x158);
                require(c+0x80==h,"component_handle_mismatch");
                for(const auto& vt:std::array<std::pair<uint64_t,uint64_t>,3>{{{0,0x56c1dd0},{8,0x56c1e00},{0x58,0x56c1f00}}})
                    require(q(io.heap(c+vt.first,8,cslot,c,0x158))==base+vt.second,"component_type_mismatch");
                require(q(io.heap(c+0x150,8,cslot,c,0x158))==u&&q(io.heap(u+0x790,8,uslot,u,0x798))==c+0x58,"manager_component_backlink_mismatch");
                require(q(io.heap(c+0x80,8,cslot,c,0x158))==raw,"component_handle_changed");
                require(components.insert(c).second&&managers.insert(u).second,"component_or_manager_duplicate");
                result.push_back({c,u,h,hslot,uslot,selected,raw,gid,static_cast<uint32_t>(index)});
            }
        }
    }
    return result;
}

inline Resource binding(Reads& io,uint64_t base,uint64_t e,uint64_t slot,const Component& c,RegisterSource source,bool include_metadata) {
    auto field=[&](uint64_t offset,uint64_t size) {
        return source==RegisterSource::None?io.heap(e+offset,size,slot,e,0x818):io.reg(e,offset,size,source);
    };
    pointer(e);range(e,0x818);
    require(q(field(0,8))==base+kResourceVtable,"resource_type_mismatch");
    require(q(field(0x100,8))==c.manager,"resource_manager_mismatch");
    Resource result;result.address=e;result.mask=q(field(0xe0,8));
    const auto gates=field(0x478,5);result.gate478=gates[0];result.gate47c=gates[4];
    result.target_mask_set=(result.mask&8)!=0;result.passes_resource_dispatch_gate=result.gate478!=0&&result.gate47c==0;
    if(include_metadata) {
        result.metadata=q(field(0x108,8));pointer(result.metadata);
        const auto meta=io.heap(result.metadata+0x14,8,e+0x108,result.metadata,0x1c);
        result.priority=scalar<int16_t>(meta);result.order_value=scalar<float>(meta,4);
        require(std::isfinite(result.order_value),"metadata_order_nonfinite");
    }
    result.holder=q(field(0x3a8,8));pointer(result.holder,true);
    if(result.holder) {
        const auto h=result.holder;
        require(q(io.heap(h,8,e+0x3a8,h,0x20))==base+kHolderVtable,"holder_type_mismatch");
        result.movie=q(io.heap(h+0x18,8,e+0x3a8,h,0x20));pointer(result.movie);
        require(q(io.heap(result.movie,8,h+0x18,result.movie,8))==base+kMovieVtable,"movie_type_mismatch");
    }
    return result;
}

inline Observation decode(Reads& io,ProfileId id,uint64_t base,const Registers& registers) {
    const auto& p=profile(id);require(registers.rip==base+p.site_rva,"hit_rip_mismatch");
    const auto bytes=gate_bytes(id);require(io.module(p.gate_rva,bytes.size())==bytes,"code_gate_mismatch");
    Observation out;out.profile_id=id;out.registered_components=discover(io,base);out.all_group_pairs_read=true;
    if(id==ProfileId::ButtonTargets) {
        const auto found=std::find_if(out.registered_components.begin(),out.registered_components.end(),[&](const Component& c){return c.manager+0x5b0==registers.rsi;});
        require(found!=out.registered_components.end(),"button_group_not_currently_registered");const auto& c=*found;
        out.component=c.component;out.manager=c.manager;out.group=registers.rsi;
        const auto g=out.group,sentinel=g+0x28;
        require(registers.r15==sentinel&&registers.rbx==sentinel,"button_loop_register_mismatch");
        const auto raw=io.heap(g,0x60,c.manager_slot,c.manager,0x798);
        require(q(raw)==base+kButtonVtable&&q(raw,8)==1&&q(raw,0x10)==2&&q(raw,0x18)==4&&q(raw,0x20)==8,"button_group_type_or_masks");
        require(raw[0x38]<=1&&raw[0x39]<=1,"button_group_flag_noncanonical");out.settled=raw[0x38]==0;
        out.target_count=scalar<uint32_t>(raw,0x3c);require(out.target_count<=32,"target_count_limit");
        auto node=q(raw,0x28);const auto tail=q(raw,0x30);auto previous=sentinel,slot=sentinel;
        std::set<uint64_t> nodes,resources;uint32_t targets=0;
        while(node!=sentinel) {
            pointer(node);require(nodes.insert(node).second&&nodes.size()<=32,"button_node_cycle_or_limit");
            const auto n=io.heap(node,24,slot,node,24);require(q(n,8)==previous,"button_node_previous_mismatch");
            const auto e=q(n,16);pointer(e);require(resources.insert(e).second,"button_resource_duplicate");
            auto value=binding(io,base,e,node+16,c,RegisterSource::None,true);value.node=node;
            if(value.target_mask_set) ++targets;
            out.resources.push_back(value);previous=node;slot=node;node=q(n);
        }
        require(tail==previous,"button_tail_mismatch");require(targets==out.target_count,"target_count_mismatch");
    } else {
        const auto e=id==ProfileId::ResourceDestructor?registers.rcx:registers.rdi;
        const auto source=id==ProfileId::ResourceDestructor?RegisterSource::Rcx:RegisterSource::Rdi;
        pointer(e);require(q(io.reg(e,0,8,source))==base+kResourceVtable,"resource_type_mismatch");
        const auto u=q(io.reg(e,0x100,8,source));
        const auto found=std::find_if(out.registered_components.begin(),out.registered_components.end(),[&](const Component& c){return c.manager==u;});
        require(found!=out.registered_components.end(),"resource_manager_not_currently_registered");const auto& c=*found;
        out.resource=e;out.manager=u;out.component=c.component;
        if(id==ProfileId::ResourceDestructor) {
            // Teardown can leave a stale holder pointer. Never chase it here.
            out.retire_existing_binding=true;
        } else {
            const auto expected=id==ProfileId::ResourceMovieBound?registers.rax:registers.rdx;
            pointer(expected);
            // Reject wrong live register before dereferencing the stored holder.
            require(q(io.reg(e,0x3a8,8,source))==expected,"holder_register_slot_mismatch");
            auto value=binding(io,base,e,0,c,source,false);
            require(value.holder!=0,"holder_missing");
            out.holder=value.holder;out.movie=value.movie;out.resources.push_back(value);
            // A store to this Resource slot also invalidates any previously
            // tracked meaning at the reused address. The new tuple is still
            // pending initialization, never an extension of the old lifetime.
            out.retire_existing_binding=true;
        }
    }
    out.registry_membership_verified=true;io.recheck();out.dependency_recheck_complete=true;return out;
}
} // namespace detail

// Success is still pending the host's same-process/build/debug-event checks.
// Any error yields no partial Observation. Raw dependencies are diagnostics.
inline Result observe(ProfileId id,std::string_view build,uint64_t module_base,
                      const Registers& registers,const Read& read,const Clock& clock,Limits limits) {
    Result result;
    try {
        (void)profile(id);
        detail::require(build==kBuild,"unsupported_build");detail::pointer(module_base);
        detail::require((module_base&0xffff)==0&&module_base<=kMaxAddress-kImageSize,"module_base_invalid");
        detail::Reads io(read,clock,module_base,limits);
        try {
            auto observation=detail::decode(io,id,module_base,registers);
            result.elapsed_ns=io.check();result.observation=std::move(observation);result.accepted=true;
        } catch(const std::exception& error) { result.error=error.what(); }
          catch(...) { result.error="observation_exception"; }
        result.read_count=io.count;result.byte_count=io.total;result.dependencies=io.evidence();
        // Evidence construction is bounded work too. A result finishing late
        // must not carry a previously accepted partial candidate.
        if(result.accepted) {
            try { result.elapsed_ns=io.check(); }
            catch(const std::exception& error) {
                result.accepted=false;result.observation=Observation{};result.error=error.what();
            } catch(...) {
                result.accepted=false;result.observation=Observation{};result.error="profile_clock_exception";
            }
        }
        result.caller_invalidate_tracked_bindings_required=!result.accepted;
    } catch(const std::exception& error) {
        result.accepted=false;result.observation=Observation{};
        result.caller_invalidate_tracked_bindings_required=true;result.error=error.what();
    } catch(...) {
        result.accepted=false;result.observation=Observation{};
        result.caller_invalidate_tracked_bindings_required=true;result.error="profile_exception";
    }
    return result;
}
} // namespace elite_ui_lifetime
