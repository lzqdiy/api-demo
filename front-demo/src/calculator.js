import Decimal from 'decimal.js'

const NumberValue = Decimal.clone({ precision: 40 })
const number = /^\d+\.?\d*(?:e[+-]?\d+)?/
const tailNumber = /\d+\.?\d*(?:e[+-]?\d+)?$/

export function format(value) {
  if (!value.isFinite() || Math.abs(value.e) > 999) throw Error('结果超出计算范围')
  return value.toSignificantDigits(20).toString()
}

// Recursive descent keeps grouping and precedence explicit without executing input.
export function evaluate(source) {
  let i = 0
  function take(token) {
    if (source[i] !== token) return false
    i++
    return true
  }
  function factor() {
    const negative = take('-')
    const root = take('√')
    let value
    if (take('(')) {
      value = sum()
      if (!take(')')) throw Error('请补全右括号')
    } else {
      const literal = source.slice(i).match(number)?.[0]
      if (!literal) throw Error('请补全算式')
      i += literal.length
      value = new NumberValue(literal)
    }
    if (root) {
      if (value.isNegative() && !value.isZero()) throw Error('负数不能开平方')
      value = value.sqrt()
    }
    while (take('²')) {
      value = value.times(value)
      format(value)
    }
    if (negative) value = value.neg()
    const percent = take('%')
    return { value: percent ? value.div(100) : value, percent }
  }
  function product() {
    let { value, percent } = factor()
    while (source[i] === '×' || source[i] === '÷') {
      const op = source[i++]
      const right = factor().value
      if (op === '÷' && right.isZero()) throw Error('除数不能为零')
      value = op === '×' ? value.times(right) : value.div(right)
      percent = false
    }
    return { value, percent }
  }
  function sum() {
    let value = product().value
    while (source[i] === '+' || source[i] === '-') {
      const op = source[i++]
      const right = product()
      const amount = right.percent ? value.times(right.value) : right.value
      value = op === '+' ? value.plus(amount) : value.minus(amount)
    }
    return value
  }
  const value = sum()
  if (i !== source.length) throw Error('请检查算式和括号')
  format(value)
  return value
}

// Apply a function to the last operand, including nested parentheses.
export function transform(source, key) {
  let start = source.length
  while (start && /[²%]/.test(source[start - 1])) start--
  if (source[start - 1] === ')') {
    let depth = 1
    start--
    while (start && depth) {
      const c = source[--start]
      if (c === ')') depth++
      if (c === '(') depth--
    }
    if (depth) throw Error('请检查括号')
    if (source[start - 1] === '√') start--
  } else {
    const match = source.slice(0, start).match(tailNumber)
    if (!match) throw Error('请先输入数字')
    start = match.index
  }
  if (source[start - 1] === '-' && (start === 1 || /[×÷+(-]/.test(source[start - 2]))) start--
  const operand = source.slice(start)
  const expressions = {
    '±': operand.startsWith('-') ? operand.slice(1) : '-' + operand,
    '√': '√(' + operand + ')',
    '1/x': '(1÷(' + operand + '))',
    'x²': '(' + operand + ')²',
  }
  return source.slice(0, start) + expressions[key]
}
