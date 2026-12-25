import argparse, requests, time, json, hmac, hashlib, threading, random
from datetime import datetime

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--base-url",default="http://localhost:8000")
    p.add_argument("--orders",type=int,default=200)
    p.add_argument("--riders",type=int,default=100)
    a=p.parse_args(); base=a.base_url
    actors=requests.post(base+"/api/eval/actors",json={"riders":a.riders,"restaurants":1,"customers":a.orders,"near":{"lat":17.385,"lng":78.4867},"rider_capacity":2}).json()
    restaurant=actors["restaurants"][0]
    for i,c in enumerate(actors["customers"]):
        headers={"Authorization":"Bearer "+c["token"],"Idempotency-Key":f"sim-{i}"}
        order=requests.post(base+"/api/orders",headers=headers,json={"restaurant_id":restaurant["id"],"total":199.0,"delivery_lat":17.39+random.random()/100,"delivery_lng":78.49+random.random()/100}).json()
        payload={"id":f"evt_sim_{i}","type":"payment.succeeded","data":{"order_id":order["id"],"amount":199.0}}
        raw=json.dumps(payload,separators=(",",":")).encode(); ts=str(int(time.time()))
        sig=hmac.new(b"whsec_aiopen_r2_test",ts.encode()+b"."+raw,hashlib.sha256).hexdigest()
        requests.post(base+"/api/payments/webhook",data=raw,headers={"Content-Type":"application/json","X-Signature":f"t={ts},v1={sig}"})
        requests.post(base+f"/api/orders/{order['id']}/status",headers={"Authorization":"Bearer "+restaurant["token"]},json={"status":"ACCEPTED"})
        requests.post(base+f"/api/orders/{order['id']}/status",headers={"Authorization":"Bearer "+restaurant["token"]},json={"status":"READY"})
    print(f"Submitted {a.orders} orders and bootstrapped {a.riders} riders.")
if __name__=="__main__": main()
