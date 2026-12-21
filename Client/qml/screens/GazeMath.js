// Normalized screen coordinates. Thresholds are experimental, not probabilities.
function sequence(shortCheck) {
    if (shortCheck) return [[.5,.5],[.18,.3],[.82,.7]]
    const training = []
    for (const x of [.1,.5,.9]) for (const y of [.15,.5,.85])
        training.push([x + (Math.random()-.5)*.06, y + (Math.random()-.5)*.05])
    training.push([.5,.5], [.25,.5], [.75,.5])
    for (let i=training.length-1; i>0; --i) {
        const j = Math.floor(Math.random()*(i+1))
        const tmp = training[i]; training[i] = training[j]; training[j] = tmp
    }
    return training.concat([[.23,.24],[.77,.27],[.5,.5],[.21,.74],[.8,.75]])
}

function distance(a,b) { return Math.hypot(a[0]-b[0], a[1]-b[1]) }
function dot(a,b) { return a.reduce((sum,v,i) => sum+v*b[i], 0) }
function inputs(f,center) {
    if (center.length === 2) return [1,(f[0]-center[0])/10,(f[1]-center[1])/10]
    return [1, (f[0]-center[0])*10, (f[1]-center[1])*5,
            (f[2]-center[2])*4, (f[3]-center[3])*4]
}

// Ridge regression with two right-hand sides. Never fit the validation targets.
function fit(samples) {
    const iris = fitModel(samples.map(s => ({target:s.target, f:s.f.slice(0,9)})),false)
    if (!iris) return null
    // Fit the two degree outputs separately. Do not assume camera orientation or viewing distance.
    const angles = samples.map(s => ({target:s.target, f:s.f.slice(9,11)}))
    iris.local = fitModel(angles,true)
    return iris
}

function fitModel(samples,local) {
    const train = samples.slice(0,12).filter(s => s.f.length === (local ? 2 : 9) && s.f.every(Number.isFinite))
    if (train.length < 10) return null
    // Reject a flat response on either axis instead of fitting noise.
    for (const axis of [0,1]) {
        const values = train.map(s => s.f[axis])
        if (Math.max(...values)-Math.min(...values) < (local ? 3 : .018)) return null
    }
    const center = train[0].f.map((_,i) => train.reduce((sum,s) => sum+s.f[i],0)/train.length)
    const rows = train.map(s => inputs(s.f,center).concat(s.target))
    const size = rows[0].length-2
    const matrix = rows[0].slice(0,size).map((_,i) => rows[0].map((_,j) =>
        rows.reduce((sum,r) => sum+r[i]*r[j], i === j && i > 0 ? .08 : 0)))
    for (let i=0; i<size; ++i) {
        const pivot = matrix[i][i]
        if (pivot < 1e-8) return null
        matrix[i] = matrix[i].map(v => v/pivot)
        for (let j=0; j<size; ++j) {
            if (i === j) continue
            const scale = matrix[j][i]
            matrix[j] = matrix[j].map((v,k) => v-scale*matrix[i][k])
        }
    }
    const model = {center, x:matrix.map(r=>r[size]), y:matrix.map(r=>r[size+1])}
    const repeated = train.filter(s => distance(s.target,[.5,.5]) < .05)
    if (repeated.length === 2) {
        const points = repeated.map(s => estimate(model,s.f).point)
        if (!points[0] || !points[1] || distance(points[0],points[1]) > .24) return null
    }
    return validate(model, samples.slice(12), 4)
}

function estimate(model,f) {
    if (!model || f.length !== model.center.length || !f.every(Number.isFinite)) return {state:"unavailable"}
    if (f.length === 2) {
        const vector = inputs(f,model.center)
        const point = [dot(vector,model.x),dot(vector,model.y)]
        return point.every(v => Number.isFinite(v) && v >= -.5 && v <= 1.5)
            ? {state:"tracked",point} : {state:"unavailable"}
    }
    const c = model.center
    if (Math.abs(f[6]-c[6]) > .105 || Math.abs(f[7]-c[7]) > .12 ||
        Math.abs(f[8]/c[8]-1) > .24 || Math.abs(f[2]-c[2]) > .2 || Math.abs(f[3]-c[3]) > .15)
        return {state:"drift"}
    const features = inputs(f,c)
    const point = [dot(features,model.x),dot(features,model.y)]
    // Coarse fallback for devices without a validated local predictor.
    const base = [.5+1.3*f[4]+2*f[2], .5+1.3*f[5]+2*f[3]]
    if (distance(point,base) > .55 || point.some(v=> !Number.isFinite(v) || v < -.5 || v > 1.5))
        return {state:"unavailable"}
    return {state:"tracked",point}
}

function validate(model, heldOut, minimum) {
    const errors = []
    for (const s of heldOut) {
        const prediction = estimate(model,s.f.slice(0,model.center.length))
        if (prediction.point) errors.push(distance(prediction.point,s.target))
    }
    if (errors.length < minimum) return null
    const error = errors.reduce((sum,v)=>sum+v,0)/errors.length
    if (error > .18 || Math.max(...errors) > .32) return null
    return Object.assign({},model,{error:Math.max(.04,error)})
}

// Scalar random-walk Kalman filter per axis. Reset across gaps, never extrapolate.
function smooth(last,point,time,error) {
    if (!last || time <= last.time || time-last.time > 2)
        return {point,time,variance:error*error}
    const predicted = last.variance + .05*(time-last.time)
    const gain = predicted/(predicted+error*error)
    return {time,variance:(1-gain)*predicted,
            point:point.map((value,i)=>last.point[i]+gain*(value-last.point[i]))}
}
