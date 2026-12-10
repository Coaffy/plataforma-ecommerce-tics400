{
  "Comment": "coordinador-pedido: saga orquestada (stock -> pago -> confirmacion -> avisos) con compensaciones",
  "StartAt": "ReservarStock",
  "States": {
    "ReservarStock": {
      "Type": "Task",
      "Resource": "${fn_stock}",
      "Parameters": {
        "accion": "reservar",
        "tienda.$": "$.tienda",
        "items.$": "$.items"
      },
      "ResultPath": null,
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.TooManyRequestsException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 10,
          "BackoffRate": 2.0,
          "MaxDelaySeconds": 30,
          "JitterStrategy": "FULL"
        },
        {
          "ErrorEquals": [
            "StockOcupado"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 6,
          "BackoffRate": 2.0,
          "MaxDelaySeconds": 10,
          "JitterStrategy": "FULL"
        },
        {
          "ErrorEquals": [
            "Lambda.ServiceException",
            "Lambda.AWSLambdaException",
            "Lambda.SdkClientException"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 3,
          "BackoffRate": 2.0
        }
      ],
      "Catch": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.error",
          "Next": "MarcarRechazado"
        }
      ],
      "Next": "MarcarStockReservado"
    },
    "MarcarStockReservado": {
      "Type": "Task",
      "Resource": "arn:aws:states:::dynamodb:updateItem",
      "Parameters": {
        "TableName": "${tabla_pedidos}",
        "Key": {
          "idPedido": {
            "S.$": "$.idPedido"
          }
        },
        "UpdateExpression": "SET estado = :e, historial = list_append(historial, :h)",
        "ExpressionAttributeValues": {
          ":e": {
            "S": "STOCK_RESERVADO"
          },
          ":h": {
            "L": [
              {
                "M": {
                  "estado": {
                    "S": "STOCK_RESERVADO"
                  },
                  "t": {
                    "S.$": "$$.State.EnteredTime"
                  }
                }
              }
            ]
          }
        }
      },
      "ResultPath": null,
      "Retry": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 3,
          "BackoffRate": 2.0
        }
      ],
      "Next": "AutorizarPago"
    },
    "AutorizarPago": {
      "Type": "Task",
      "Resource": "${fn_pago}",
      "Parameters": {
        "accion": "autorizar",
        "idPedido.$": "$.idPedido",
        "monto.$": "$.monto",
        "tokenPago.$": "$.tokenPago"
      },
      "ResultPath": "$.pago",
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.TooManyRequestsException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 10,
          "BackoffRate": 2.0,
          "MaxDelaySeconds": 30,
          "JitterStrategy": "FULL"
        },
        {
          "ErrorEquals": [
            "PasarelaNoDisponible"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 3,
          "BackoffRate": 2.0
        },
        {
          "ErrorEquals": [
            "Lambda.ServiceException",
            "Lambda.AWSLambdaException",
            "Lambda.SdkClientException"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 3,
          "BackoffRate": 2.0
        }
      ],
      "Catch": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.error",
          "Next": "LiberarStock"
        }
      ],
      "Next": "MarcarPagoAutorizado"
    },
    "MarcarPagoAutorizado": {
      "Type": "Task",
      "Resource": "arn:aws:states:::dynamodb:updateItem",
      "Parameters": {
        "TableName": "${tabla_pedidos}",
        "Key": {
          "idPedido": {
            "S.$": "$.idPedido"
          }
        },
        "UpdateExpression": "SET estado = :e, historial = list_append(historial, :h)",
        "ExpressionAttributeValues": {
          ":e": {
            "S": "PAGO_AUTORIZADO"
          },
          ":h": {
            "L": [
              {
                "M": {
                  "estado": {
                    "S": "PAGO_AUTORIZADO"
                  },
                  "t": {
                    "S.$": "$$.State.EnteredTime"
                  }
                }
              }
            ]
          }
        }
      },
      "ResultPath": null,
      "Retry": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 3,
          "BackoffRate": 2.0
        }
      ],
      "Next": "CobrarPago"
    },
    "CobrarPago": {
      "Type": "Task",
      "Resource": "${fn_pago}",
      "Parameters": {
        "accion": "cobrar",
        "idAutorizacion.$": "$.pago.idAutorizacion"
      },
      "ResultPath": null,
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.TooManyRequestsException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 10,
          "BackoffRate": 2.0,
          "MaxDelaySeconds": 30,
          "JitterStrategy": "FULL"
        },
        {
          "ErrorEquals": [
            "PasarelaNoDisponible"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 3,
          "BackoffRate": 2.0
        },
        {
          "ErrorEquals": [
            "Lambda.ServiceException",
            "Lambda.AWSLambdaException",
            "Lambda.SdkClientException"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 3,
          "BackoffRate": 2.0
        }
      ],
      "Catch": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.error",
          "Next": "AnularAutorizacion"
        }
      ],
      "Next": "VenderStock"
    },
    "VenderStock": {
      "Type": "Task",
      "Resource": "${fn_stock}",
      "Parameters": {
        "accion": "vender",
        "tienda.$": "$.tienda",
        "items.$": "$.items"
      },
      "ResultPath": null,
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.TooManyRequestsException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 10,
          "BackoffRate": 2.0,
          "MaxDelaySeconds": 30,
          "JitterStrategy": "FULL"
        },
        {
          "ErrorEquals": [
            "StockOcupado"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 6,
          "BackoffRate": 2.0,
          "MaxDelaySeconds": 10,
          "JitterStrategy": "FULL"
        },
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 5,
          "BackoffRate": 2.0
        }
      ],
      "Catch": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.error",
          "Next": "RequiereRevision"
        }
      ],
      "Next": "MarcarConfirmado"
    },
    "MarcarConfirmado": {
      "Type": "Task",
      "Resource": "arn:aws:states:::dynamodb:updateItem",
      "Parameters": {
        "TableName": "${tabla_pedidos}",
        "Key": {
          "idPedido": {
            "S.$": "$.idPedido"
          }
        },
        "UpdateExpression": "SET estado = :e, historial = list_append(historial, :h)",
        "ExpressionAttributeValues": {
          ":e": {
            "S": "CONFIRMADO"
          },
          ":h": {
            "L": [
              {
                "M": {
                  "estado": {
                    "S": "CONFIRMADO"
                  },
                  "t": {
                    "S.$": "$$.State.EnteredTime"
                  }
                }
              }
            ]
          }
        }
      },
      "ResultPath": null,
      "Retry": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 3,
          "BackoffRate": 2.0
        }
      ],
      "Next": "Avisar"
    },
    "Avisar": {
      "Type": "Task",
      "Resource": "${fn_notificacion}",
      "Parameters": {
        "tipo": "confirmado",
        "idPedido.$": "$.idPedido",
        "tienda.$": "$.tienda",
        "emailCliente.$": "$.emailCliente",
        "monto.$": "$.monto",
        "items.$": "$.items"
      },
      "ResultPath": null,
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.TooManyRequestsException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 10,
          "BackoffRate": 2.0,
          "MaxDelaySeconds": 30,
          "JitterStrategy": "FULL"
        },
        {
          "ErrorEquals": [
            "Lambda.ServiceException",
            "Lambda.AWSLambdaException",
            "Lambda.SdkClientException"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 3,
          "BackoffRate": 2.0
        }
      ],
      "Catch": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.errorAviso",
          "Next": "Confirmado"
        }
      ],
      "Next": "Confirmado"
    },
    "Confirmado": {
      "Type": "Succeed"
    },
    "AnularAutorizacion": {
      "Type": "Task",
      "Resource": "${fn_pago}",
      "Parameters": {
        "accion": "anular",
        "idAutorizacion.$": "$.pago.idAutorizacion"
      },
      "ResultPath": null,
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.TooManyRequestsException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 10,
          "BackoffRate": 2.0,
          "MaxDelaySeconds": 30,
          "JitterStrategy": "FULL"
        },
        {
          "ErrorEquals": [
            "Lambda.ServiceException",
            "Lambda.AWSLambdaException",
            "Lambda.SdkClientException"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 3,
          "BackoffRate": 2.0
        }
      ],
      "Next": "LiberarStock"
    },
    "LiberarStock": {
      "Type": "Task",
      "Resource": "${fn_stock}",
      "Parameters": {
        "accion": "liberar",
        "tienda.$": "$.tienda",
        "items.$": "$.items"
      },
      "ResultPath": null,
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.TooManyRequestsException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 10,
          "BackoffRate": 2.0,
          "MaxDelaySeconds": 30,
          "JitterStrategy": "FULL"
        },
        {
          "ErrorEquals": [
            "StockOcupado"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 6,
          "BackoffRate": 2.0,
          "MaxDelaySeconds": 10,
          "JitterStrategy": "FULL"
        },
        {
          "ErrorEquals": [
            "Lambda.ServiceException",
            "Lambda.AWSLambdaException",
            "Lambda.SdkClientException"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 3,
          "BackoffRate": 2.0
        }
      ],
      "Next": "MarcarRechazado"
    },
    "MarcarRechazado": {
      "Type": "Task",
      "Resource": "arn:aws:states:::dynamodb:updateItem",
      "Parameters": {
        "TableName": "${tabla_pedidos}",
        "Key": {
          "idPedido": {
            "S.$": "$.idPedido"
          }
        },
        "UpdateExpression": "SET estado = :e, historial = list_append(historial, :h), motivo = :m",
        "ExpressionAttributeValues": {
          ":e": {
            "S": "RECHAZADO"
          },
          ":h": {
            "L": [
              {
                "M": {
                  "estado": {
                    "S": "RECHAZADO"
                  },
                  "t": {
                    "S.$": "$$.State.EnteredTime"
                  }
                }
              }
            ]
          },
          ":m": {
            "S.$": "$.error.Error"
          }
        }
      },
      "ResultPath": null,
      "Retry": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 3,
          "BackoffRate": 2.0
        }
      ],
      "Next": "NotificarRechazo"
    },
    "NotificarRechazo": {
      "Type": "Task",
      "Resource": "${fn_notificacion}",
      "Parameters": {
        "tipo": "rechazado",
        "idPedido.$": "$.idPedido",
        "emailCliente.$": "$.emailCliente",
        "motivo.$": "$.error.Error"
      },
      "ResultPath": null,
      "Retry": [
        {
          "ErrorEquals": [
            "Lambda.TooManyRequestsException"
          ],
          "IntervalSeconds": 2,
          "MaxAttempts": 10,
          "BackoffRate": 2.0,
          "MaxDelaySeconds": 30,
          "JitterStrategy": "FULL"
        },
        {
          "ErrorEquals": [
            "Lambda.ServiceException",
            "Lambda.AWSLambdaException",
            "Lambda.SdkClientException"
          ],
          "IntervalSeconds": 1,
          "MaxAttempts": 3,
          "BackoffRate": 2.0
        }
      ],
      "Catch": [
        {
          "ErrorEquals": [
            "States.ALL"
          ],
          "ResultPath": "$.errorAviso",
          "Next": "Rechazado"
        }
      ],
      "Next": "Rechazado"
    },
    "Rechazado": {
      "Type": "Succeed"
    },
    "RequiereRevision": {
      "Type": "Fail",
      "Error": "RequiereRevision",
      "Cause": "El pago se cobro pero no se pudo descontar el stock; revisar manualmente"
    }
  }
}
