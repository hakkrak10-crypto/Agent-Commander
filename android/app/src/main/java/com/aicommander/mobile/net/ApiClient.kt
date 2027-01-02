package com.aicommander.mobile.net

import com.aicommander.mobile.data.AdresseServeur
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONObject
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL

sealed class ApiResult<out T> {
    data class Ok<T>(val valeur: T) : ApiResult<T>()
    data class Err(
        val message: String,
        val statut: Int? = null,
        val code: String? = null
    ) : ApiResult<Nothing>()
}

/**
 * Client minimal de l'API d'AI Commander : HttpURLConnection, aucun dependance
 * reseau tierce. Toutes les routes sont sous /api/v1 et exigent le jeton.
 */
class ApiClient(private val baseUrl: String, private val token: String) {

    suspend fun get(chemin: String): ApiResult<JSONObject> = requete("GET", chemin, null)

    suspend fun post(chemin: String, corps: JSONObject): ApiResult<JSONObject> =
        requete("POST", chemin, corps)

    private suspend fun requete(
        methode: String,
        chemin: String,
        corps: JSONObject?
    ): ApiResult<JSONObject> = withContext(Dispatchers.IO) {
        // Regle de transport, verifiee ici aussi : le http en clair ne passe que
        // pour une adresse locale ou privee, quel que soit l'appelant.
        AdresseServeur.refus(baseUrl)?.let { return@withContext ApiResult.Err(it) }
        var connexion: HttpURLConnection? = null
        try {
            val adresse = URL(baseUrl.trimEnd('/') + "/api/v1" + chemin)
            connexion = (adresse.openConnection() as HttpURLConnection).apply {
                requestMethod = methode
                connectTimeout = 15_000
                readTimeout = 45_000
                setRequestProperty("Authorization", "Bearer $token")
                setRequestProperty("Accept", "application/json")
                if (corps != null) {
                    doOutput = true
                    setRequestProperty("Content-Type", "application/json; charset=utf-8")
                }
            }
            if (corps != null) {
                connexion.outputStream.use { it.write(corps.toString().toByteArray(Charsets.UTF_8)) }
            }
            val statut = connexion.responseCode
            val flux = if (statut in 200..299) connexion.inputStream else connexion.errorStream
            val texte = flux?.bufferedReader()?.use { it.readText() }.orEmpty()
            if (statut in 200..299) {
                ApiResult.Ok(if (texte.isBlank()) JSONObject() else JSONObject(texte))
            } else {
                var message = "Erreur HTTP $statut"
                var code: String? = null
                try {
                    val objet = JSONObject(texte)
                    message = objet.optString("erreur", message)
                    code = if (objet.isNull("code")) null else objet.optString("code")
                } catch (_: Exception) {
                    // corps non JSON : on garde le message HTTP
                }
                ApiResult.Err(message, statut, code)
            }
        } catch (e: IOException) {
            ApiResult.Err("Serveur injoignable. Vérifie l'adresse, le réseau et le proxy.")
        } catch (e: Exception) {
            ApiResult.Err("Reponse illisible du serveur.")
        } finally {
            connexion?.disconnect()
        }
    }
}
