set -u
NS=rift-eval-probe
ip netns add $NS
ip link add rift-pv0 type veth peer name rift-pv1
ip link set rift-pv0 netns $NS
ip link set rift-pv1 netns $NS
E="ip netns exec $NS"
$E ip addr add 10.201.0.1/24 dev rift-pv0; $E ip link set rift-pv0 up; $E ip link set rift-pv1 up; $E ip link set lo up
$E tc qdisc add dev rift-pv0 root handle 1: prio bands 3 priomap 2 2 2 2 2 2 2 2 2 2 2 2 2 2 2 2 && echo "rc=0 prio"
$E tc qdisc add dev rift-pv0 parent 1:1 handle 10: netem delay 10.0ms 1.0ms distribution normal loss 0.0% && echo "rc=0 netem"
$E tc filter add dev rift-pv0 parent 1: protocol ip prio 1 u32 match ip dst 10.201.0.2/32 flowid 1:1 && echo "rc=0 filter"
echo "== tc -j qdisc show"; $E tc -j qdisc show dev rift-pv0
echo; echo "== tc -j filter show"; $E tc -j filter show dev rift-pv0
echo; echo "== tc -s filter show (raw u32 key)"; $E tc filter show dev rift-pv0
echo "== teardown"
$E tc filter del dev rift-pv0 parent 1: protocol ip prio 1 && echo rc=0
$E tc qdisc del dev rift-pv0 parent 1:1 handle 10: && echo rc=0
$E tc qdisc del dev rift-pv0 root handle 1: && echo rc=0
$E tc -j qdisc show dev rift-pv0
ip netns del $NS; ip link del rift-pv1 2>/dev/null; ip netns list; echo "ns-deleted"
